"""True ortho opcional, em um passo à parte, sobre um projeto já processado.

O ortomosaico do ODM é montado sobre uma malha 2,5D: nas paredes ela vira rampa e a foto é esticada
(derretimento). Aqui cada célula do ortomosaico escolhe a foto que realmente a enxerga:

  1. superfície = DSM do ODM, com as bordas dos prédios afiadas (só onde há prédio: nDSM alto, sem vegetação);
  2. visibilidade por z-buffer em cada foto, usando as poses ajustadas do OpenSfM;
  3. melhor foto = a mais próxima da vertical entre as que veem a célula;
  4. vazios pequenos são preenchidos pela vizinhança; os grandes (paredes que nenhuma lente alcança) ficam
     transparentes (alfa 0) e viram polígonos de "baixa confiança".

Não altera nenhum produto do ODM: grava em <projeto>/true_ortho/. Roda em subprocesso:
    python true_ortho.py <pasta_projeto> <epsg> [processos] [fator_resolucao]
"""
import json
import os
import sys
import time

import numpy as np

PASTA_SAIDA = 'true_ortho'
ARQ_STATUS = 'studio_trueortho.json'
ARQ_CANCELAR = 'studio_trueortho_cancelar'
TAM_BLOCO = 1200          # células por lado, sem a borda
VAZIO_PEQUENO_M2 = 0.4    # vazios menores que isto são preenchidos (palpite inicial, não calibrado)
LIMITE_PREDIO_M = 2.0     # nDSM acima disto, fora da vegetação, é considerado prédio
SALTO_BORDA_M = 1.0       # variação local que caracteriza uma borda de prédio
RAIO_AFIAR_M = 0.3
HALO_M = 2.0              # borda lida a mais em cada bloco para o afiamento e a visibilidade não terem emenda


# ---------------------------------------------------------------- funções puras (testáveis sem o OpenSfM)
def afiar(z, raio, iteracoes=4, salto=SALTO_BORDA_M):
    """Filtro de choque morfológico: nas rampas (variação local > salto) leva cada célula ao topo ou à
    base, o que estiver mais próximo. Fora das bordas não altera nada."""
    from scipy import ndimage as ndi
    yy, xx = np.ogrid[-raio:raio + 1, -raio:raio + 1]
    fp = (xx ** 2 + yy ** 2) <= raio ** 2
    for _ in range(iteracoes):
        dil = ndi.grey_dilation(z, footprint=fp)
        ero = ndi.grey_erosion(z, footprint=fp)
        alvo = np.where(dil - z < z - ero, dil, ero)
        z = np.where((dil - ero) > salto, alvo, z)
    return z


def mascara_predios(ndsm, exg, res):
    """Prédios: nDSM alto e sem verde, sem manchas finas (copas, fios) — só massas maiores que ~1,5 m."""
    from scipy import ndimage as ndi
    veg = ndi.binary_opening(exg > 0.08, iterations=2)
    m = ndi.binary_opening((ndsm > LIMITE_PREDIO_M) & ~veg, iterations=max(1, int(0.25 / res)))
    return ndi.binary_opening(m, structure=np.ones((max(2, int(1.5 / res)),) * 2))


def superficie(z0, ndsm, exg, res):
    """DSM com bordas de prédio afiadas, só na vizinhança (1 m) dos prédios."""
    from scipy import ndimage as ndi
    pred = mascara_predios(ndsm, exg, res)
    zona = ndi.binary_dilation(pred, iterations=max(1, int(1.0 / res)))
    if not zona.any():
        return z0
    return np.where(zona, afiar(z0, max(2, int(round(RAIO_AFIAR_M / res)))), z0)


def preencher_vazios(img, vazio, res, limite_m2=VAZIO_PEQUENO_M2):
    """img: HxWx3 uint8; vazio: HxW bool. Preenche os vazios pequenos pela vizinhança e devolve
    (img, vazio_restante, fracao_preenchida_do_total)."""
    from scipy import ndimage as ndi
    if not vazio.any():
        return img, vazio, 0.0
    lab, n = ndi.label(vazio)
    tam = ndi.sum(vazio, lab, range(1, n + 1))
    pequenos = np.isin(lab, 1 + np.where(tam * res * res < limite_m2)[0])
    if pequenos.any():
        import cv2  # só aqui: está no Python do ODM, e não é preciso para quem não preenche
        img = cv2.inpaint(np.ascontiguousarray(img), pequenos.astype(np.uint8) * 255, 4, cv2.INPAINT_TELEA)
    return img, vazio & ~pequenos, float(pequenos.sum()) / vazio.size


def blocos(linhas, colunas, tam):
    """Janelas (linha, coluna, altura, largura) que cobrem a grade."""
    for r in range(0, linhas, tam):
        for c in range(0, colunas, tam):
            yield (r, c, min(tam, linhas - r), min(tam, colunas - c))


# ---------------------------------------------------------------- ambiente
def preparar_ambiente(raiz_odm):
    """Mesmo preparo do executor: GDAL/PROJ/PDAL e o OpenSfM do ODM precisam achar DLLs e dados."""
    bin_odm = os.path.join(raiz_odm, 'app', 'SuperBuild', 'install', 'bin')
    if os.path.isdir(bin_odm):
        os.environ['PATH'] = bin_odm + os.pathsep + os.environ.get('PATH', '')
        if hasattr(os, 'add_dll_directory'):
            os.add_dll_directory(bin_odm)
    for var, sub in (('GDAL_DATA', 'gdal'), ('PROJ_LIB', 'proj'), ('PROJ_DATA', 'proj')):
        d = os.path.join(bin_odm, 'data', sub)
        if os.path.isdir(d):
            os.environ[var] = d
    sys.path.insert(0, os.path.join(bin_odm, 'opensfm'))


def gravar_status(pasta, dados):
    caminho = os.path.join(pasta, ARQ_STATUS)
    with open(caminho + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    for _ in range(20):
        try:
            os.replace(caminho + '.tmp', caminho)
            return
        except PermissionError:
            time.sleep(0.05)


# ---------------------------------------------------------------- trabalhador (um por processo)
_C = {}


def _iniciar(pasta, epsg, fator):
    import rasterio
    from pyproj import Transformer
    from scipy import ndimage as ndi  # noqa: F401
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import precisao as pr
    from opensfm import io as of_io

    ref = json.load(open(os.path.join(pasta, 'opensfm', 'reference_lla.json')))
    recs = of_io.reconstructions_from_json(pr._sem_pontos_3d(os.path.join(pasta, 'opensfm', 'reconstruction.topocentric.json')))
    _C['recs'] = recs  # as fotos (shots) pertencem à reconstrução: sem esta referência o objeto C++ é destruído
    _C['shots'] = {n: s for r in recs for n, s in r.shots.items()}
    _C['nomes'] = list(_C['shots'])
    _C['pasta'] = pasta
    _C['fator'] = fator
    t_geo = Transformer.from_crs('EPSG:%d' % epsg, 'EPSG:4979', always_xy=True)
    t_ecef = Transformer.from_crs('EPSG:4979', 'EPSG:4978', always_xy=True)
    lat0, lon0, alt0 = ref['latitude'], ref['longitude'], ref['altitude']
    x0, y0, z0 = t_ecef.transform(lon0, lat0, alt0)
    sl, cl, so, co = np.sin(np.radians(lat0)), np.cos(np.radians(lat0)), np.sin(np.radians(lon0)), np.cos(np.radians(lon0))
    _C['R'] = np.array([[-so, co, 0], [-sl * co, -sl * so, cl], [cl * co, cl * so, sl]])
    _C['t'] = (t_geo, t_ecef, (x0, y0, z0))
    for chave, nome in (('dsm', 'dsm.tif'), ('dtm', 'dtm.tif')):
        with rasterio.open(os.path.join(pasta, 'odm_dem', nome)) as d:
            a = d.read(1).astype('float32')
            a[a == d.nodata] = np.nan
            a = np.where(np.isnan(a), np.nanmedian(a), a).astype('float32')
            _C[chave] = (a, d.bounds.left, d.bounds.top, d.res[0])
    _C['orto'] = rasterio.open(os.path.join(pasta, 'odm_orthophoto', 'odm_orthophoto.tif'))
    _C['cache'] = {}


def _topo(x, y, z):
    t_geo, t_ecef, (x0, y0, z0) = _C['t']
    lon, lat, h = t_geo.transform(x.ravel(), y.ravel(), z.ravel())
    ex, ey, ez = t_ecef.transform(lon, lat, h)
    return (_C['R'] @ np.vstack([ex - x0, ey - y0, ez - z0])).T


def _amostrar(chave, xs, ys):
    from scipy import ndimage as ndi
    a, esq, topo, res = _C[chave]
    return ndi.map_coordinates(a, [(topo - ys) / res - 0.5, (xs - esq) / res - 0.5], order=1, mode='nearest')


def _foto(nome):
    import cv2
    c = _C['cache']
    if nome in c:
        c[nome] = c.pop(nome)  # LRU
        return c[nome]
    img = None
    for sub in ('images', 'images_fora_da_area'):
        img = cv2.imread(os.path.join(_C['pasta'], sub, nome), cv2.IMREAD_COLOR)
        if img is not None:
            break
    c[nome] = img
    while len(c) > 5:
        c.pop(next(iter(c)))
    return img


def _candidatas(pts):
    """Fotos que enxergam alguma amostra do bloco (margem de 20% do quadro)."""
    idx = np.linspace(0, len(pts) - 1, min(60, len(pts))).astype(int)
    amostra = pts[idx]
    saida = []
    for n in _C['nomes']:
        s = _C['shots'][n]
        c = s.pose.transform_many(amostra)
        ok = c[:, 2] > 1.0
        if not ok.any():
            continue
        uv = s.camera.project_many(c[ok])
        w, h = s.camera.width, s.camera.height
        m = max(w, h)
        u, v = uv[:, 0] * m + w / 2, uv[:, 1] * m + h / 2
        if ((u > -0.2 * w) & (u < 1.2 * w) & (v > -0.2 * h) & (v < 1.2 * h)).any():
            saida.append(n)
    return saida


def _renderizar(args):
    """Um bloco: devolve (janela, rgba uint8 sem a borda, vazio_grande reduzido, estatísticas)."""
    import cv2
    import rasterio
    from rasterio.windows import Window
    r0, c0, h, w = args['janela']
    fator = _C['fator']
    orto = _C['orto']
    res = orto.res[0] * fator
    esq, topo = orto.bounds.left, orto.bounds.top
    halo = int(np.ceil(HALO_M / res))
    ri, ci = max(0, r0 - halo), max(0, c0 - halo)
    rf, cf = min(args['linhas'], r0 + h + halo), min(args['colunas'], c0 + w + halo)
    hh, ww = rf - ri, cf - ci
    xs = esq + (ci + np.arange(ww) + 0.5) * res
    ys = topo - (ri + np.arange(hh) + 0.5) * res
    XX, YY = np.meshgrid(xs, ys)
    # o ortomosaico do ODM: cor para separar a vegetação e o recorte (alfa) da área de interesse
    janela_odm = Window(ci * fator, ri * fator, ww * fator, hh * fator)
    bandas = orto.read(window=janela_odm, out_shape=(orto.count, hh, ww), resampling=rasterio.enums.Resampling.average,
                       boundless=True, fill_value=0)
    rgb = bandas[:3].astype('float32') / 255.0
    area = bandas[3] > 0 if orto.count >= 4 else np.ones((hh, ww), bool)
    z0 = _amostrar('dsm', XX, YY)
    ndsm = z0 - _amostrar('dtm', XX, YY)
    exg = 2 * rgb[1] - rgb[0] - rgb[2]
    Z = superficie(z0, ndsm, exg, res)
    cortar = (slice(r0 - ri, r0 - ri + h), slice(c0 - ci, c0 - ci + w))
    if not area[cortar].any():
        rgba = np.zeros((h, w, 4), np.uint8)
        return args['janela'], rgba, np.zeros((h, w), bool), {'celulas': 0, 'sem_foto': 0, 'preenchido': 0}
    pts = _topo(XX, YY, Z)
    melhor = np.full(len(pts), -2.0, np.float32)
    cam = np.full(len(pts), -1, np.int32)
    pu = np.zeros(len(pts), np.float32)
    pv = np.zeros(len(pts), np.float32)
    up = pts[:, 2]
    usar = _candidatas(pts)
    for n in usar:
        i = _C['nomes'].index(n)
        s = _C['shots'][n]
        W_, H_ = s.camera.width, s.camera.height
        c = s.pose.transform_many(pts)
        depth = c[:, 2]
        ok = depth > 1.0
        uv = np.zeros((len(pts), 2))
        uv[ok] = s.camera.project_many(c[ok])
        m = max(W_, H_)
        u = uv[:, 0] * m + W_ / 2 - 0.5
        v = uv[:, 1] * m + H_ / 2 - 0.5
        ok &= (u >= 0) & (u < W_ - 1) & (v >= 0) & (v < H_ - 1)
        if not ok.any():
            continue
        ds = 4
        wb, hb = W_ // ds + 1, H_ // ds + 1
        k = (v[ok] // ds).astype(np.int64) * wb + (u[ok] // ds).astype(np.int64)
        zb = np.full(wb * hb, np.inf)
        np.minimum.at(zb, k, depth[ok])
        vis = np.zeros(len(pts), bool)
        vis[ok] = depth[ok] <= zb[k] + 0.15
        o = s.pose.get_origin()
        dist = np.linalg.norm(pts - o, axis=1)
        score = ((o[2] - up) / np.maximum(dist, 1e-6)).astype(np.float32)
        sel = vis & (score > melhor)
        melhor[sel] = score[sel]
        cam[sel] = i
        pu[sel], pv[sel] = u[sel], v[sel]
    img = np.zeros((len(pts), 3), np.uint8)
    for i in np.unique(cam[cam >= 0]):
        sel = cam == i
        foto = _foto(_C['nomes'][i])
        k = int(sel.sum())
        L = 1000
        linhas = (k + L - 1) // L
        mx, my = np.zeros(linhas * L, np.float32), np.zeros(linhas * L, np.float32)
        mx[:k], my[:k] = pu[sel], pv[sel]
        img[sel] = cv2.remap(foto, mx.reshape(linhas, L), my.reshape(linhas, L), cv2.INTER_LINEAR).reshape(-1, 3)[:k]
    img = img.reshape(hh, ww, 3)[cortar]
    area = area[cortar]
    vazio = (cam < 0).reshape(hh, ww)[cortar] & area
    celulas = int(area.sum())
    img, vazio, fr = preencher_vazios(img, vazio, res)
    alfa = (area & ~vazio).astype(np.uint8) * 255
    rgba = np.dstack([img[:, :, 2], img[:, :, 1], img[:, :, 0], alfa])  # BGR -> RGB
    return args['janela'], rgba, vazio, {'celulas': celulas, 'sem_foto': int(vazio.sum()), 'preenchido': int(fr * vazio.size)}


# ---------------------------------------------------------------- orquestração
def executar(pasta, epsg, processos=3, fator=1):
    import multiprocessing as mp
    import rasterio
    from rasterio.transform import Affine
    t0 = time.time()
    saida = os.path.join(pasta, PASTA_SAIDA)
    os.makedirs(saida, exist_ok=True)
    arq_cancelar = os.path.join(pasta, ARQ_CANCELAR)
    if os.path.exists(arq_cancelar):
        os.remove(arq_cancelar)
    status = {'estado': 'preparando', 'inicio': t0, 'blocos_total': 0, 'blocos_feitos': 0, 'fator': fator}
    gravar_status(pasta, status)
    with rasterio.open(os.path.join(pasta, 'odm_orthophoto', 'odm_orthophoto.tif')) as d:
        linhas, colunas = d.height // fator, d.width // fator
        res = d.res[0] * fator
        transform = Affine(res, 0, d.bounds.left, 0, -res, d.bounds.top)
    lista = [{'janela': j, 'linhas': linhas, 'colunas': colunas} for j in blocos(linhas, colunas, TAM_BLOCO)]
    status.update(estado='rodando', blocos_total=len(lista))
    gravar_status(pasta, status)
    destino = os.path.join(saida, 'true_ortho.tif')
    perfil = dict(driver='GTiff', width=colunas, height=linhas, count=4, dtype='uint8', crs='EPSG:%d' % epsg, transform=transform,
                  tiled=True, blockxsize=256, blockysize=256, compress='deflate', predictor=2, BIGTIFF='IF_SAFER',
                  photometric='RGB', alpha='YES')
    # máscara de baixa confiança em resolução reduzida (célula ~0,15 m) para virar polígono no fim
    red = max(1, int(round(0.15 / res)))
    mascara = np.zeros(((linhas + red - 1) // red, (colunas + red - 1) // red), bool)
    total = {'celulas': 0, 'sem_foto': 0, 'preenchido': 0}
    cancelado = False
    from rasterio.windows import Window
    with rasterio.open(destino + '.tmp', 'w', **perfil) as dst:
        ctx = mp.get_context('spawn')
        with ctx.Pool(processos, initializer=_iniciar, initargs=(pasta, epsg, fator)) as pool:
            for (r0, c0, h, w), rgba, vazio, est in pool.imap_unordered(_renderizar, lista):
                dst.write(np.moveaxis(rgba, 2, 0), window=Window(c0, r0, w, h))
                if vazio.any():
                    rr, cc = np.nonzero(vazio)
                    mascara[(r0 + rr) // red, (c0 + cc) // red] = True
                for k in total:
                    total[k] += est[k]
                status['blocos_feitos'] += 1
                status['decorrido'] = time.time() - t0
                gravar_status(pasta, status)
                if os.path.exists(arq_cancelar):
                    cancelado = True
                    pool.terminate()
                    break
    if cancelado:
        os.remove(destino + '.tmp')
        status.update(estado='cancelado', fim=time.time())
        gravar_status(pasta, status)
        return status
    os.replace(destino + '.tmp', destino)
    with rasterio.open(destino, 'r+') as dst:
        dst.build_overviews([2, 4, 8, 16], rasterio.enums.Resampling.average)
    poligonos = _poligonos(mascara, transform, red, epsg, os.path.join(saida, 'baixa_confianca.gpkg'))
    status.update(estado='concluido', fim=time.time(), decorrido=time.time() - t0, poligonos=poligonos,
                  celulas=total['celulas'], pct_sem_foto=100.0 * total['sem_foto'] / max(1, total['celulas']),
                  pct_preenchido=100.0 * total['preenchido'] / max(1, total['celulas']))
    gravar_status(pasta, status)
    return status


def _poligonos(mascara, transform, red, epsg, destino):
    """Polígonos das áreas sem foto (baixa confiança) a partir da máscara reduzida."""
    import rasterio.features
    from rasterio.transform import Affine
    from shapely.geometry import mapping, shape
    t = Affine(transform.a * red, 0, transform.c, 0, transform.e * red, transform.f)
    geoms = [shape(g).buffer(0) for g, v in rasterio.features.shapes(mascara.astype('uint8'), mask=mascara, transform=t) if v == 1]
    import fiona
    esquema = {'geometry': 'Polygon', 'properties': {'area_m2': 'float'}}
    if os.path.exists(destino):
        os.remove(destino)
    n = 0
    with fiona.open(destino, 'w', driver='GPKG', crs='EPSG:%d' % epsg, schema=esquema, layer='baixa_confianca') as f:
        for g in geoms:
            for p in (g.geoms if g.geom_type == 'MultiPolygon' else [g]):
                f.write({'geometry': mapping(p), 'properties': {'area_m2': round(p.area, 2)}})
                n += 1
    return n


if __name__ == '__main__':
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    preparar_ambiente(raiz)
    a = sys.argv
    executar(a[1], int(a[2]), int(a[3]) if len(a) > 3 else 3, int(a[4]) if len(a) > 4 else 1)
