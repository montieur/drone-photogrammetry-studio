"""
Precisão cartográfica: pontos de checagem triangulados na aerotriangulação e avaliação
pelas normas brasileiras (Decreto 89.817/1984, ET-CQDG / PEC-PCD).

Triangulação: cada ponto marcado nas fotos vira um raio a partir da câmera ajustada pelo
OpenSfM; a interseção (mínimos quadrados) dá E, N, H do ponto no modelo, sem depender de
cliques no ortomosaico. Para pontos de checagem (não usados no ajuste) isso mede a exatidão
real do bloco; para pontos de controle mostra o resíduo do ajuste.

Avaliação (ET-CQDG): a classe PEC-PCD exige, ao mesmo tempo, 90% dos pontos com erro até o
PEC e erro médio quadrático (EMQ) até o EP. Além disso, segue a prática da análise de
qualidade posicional: só pontos independentes do ajuste, amostra suficiente, teste de
tendência (t de Student), discrepâncias anômalas e distribuição espacial dos pontos.
"""
import json
import math
import os

import numpy as np

# PEC-PCD (Decreto 89.817/1984 e ET-CQDG): planimetria em mm na escala; altimetria em fração da equidistância
PEC_PLANI = [('A', 0.28, 0.17), ('B', 0.5, 0.3), ('C', 0.8, 0.5), ('D', 1.0, 0.6)]
PEC_ALTI = [('A', 0.27, 0.17), ('B', 0.5, 0.33), ('C', 0.6, 0.4), ('D', 0.75, 0.5)]
ESCALAS = [500, 1000, 2000, 5000, 10000]
EQUIDISTANCIAS = [0.5, 1.0, 2.0, 5.0]
AMOSTRA_MINIMA = 20      # abaixo disso a classificação é indicativa
ALFA_TENDENCIA = 0.10    # nível de significância do teste de tendência (90% de confiança)


# ---------------------------------------------------------------- triangulação

def _offset(pasta_projeto):
    with open(os.path.join(pasta_projeto, 'odm_georeferencing', 'coords.txt'), encoding='utf-8') as f:
        linhas = f.read().split('\n')
    zona = linhas[0].strip()  # ex.: "WGS84 UTM 24S"
    ox, oy = map(float, linhas[1].split()[:2])
    return zona, ox, oy


def _epsg_utm_wgs84(zona):
    num = int(''.join(c for c in zona.split()[-1] if c.isdigit()))
    return (32700 if zona.strip().upper().endswith('S') else 32600) + num


def triangular(pasta_projeto, marcas, reconstrucao=None, referencia_lla=None):
    """marcas: {nome: [{'foto', 'x', 'y'}]} em pixels da foto original.
    Por padrão lê opensfm/reconstruction.json do projeto (UTM do ODM menos o deslocamento de coords.txt).
    Com reconstrucao + referencia_lla, lê uma reconstrução topocêntrica do OpenSfM e devolve lon/lat (EPSG:4326).
    Devolve {nome: {'E', 'N', 'Z', 'fotos', 'residuo_px', 'angulo', 'epsg'}}."""
    from opensfm import features as of_features
    from opensfm import io as of_io
    topo = os.path.join(pasta_projeto, 'opensfm', 'reconstruction.topocentric.json')
    if reconstrucao is None and os.path.exists(topo):
        # o ajuste de fato é topocêntrico; o reconstruction.json convertido para UTM pelo ODM
        # aproxima a transformação e desvia até ~0,2 m (teste com 412 fotos)
        reconstrucao, referencia_lla = topo, os.path.join(pasta_projeto, 'opensfm', 'reference_lla.json')
    with open(reconstrucao or os.path.join(pasta_projeto, 'opensfm', 'reconstruction.json'), encoding='utf-8') as f:
        recs = of_io.reconstructions_from_json(json.load(f))
    if referencia_lla:
        from opensfm import geo
        with open(referencia_lla, encoding='utf-8') as f:
            ref = json.load(f)
        zona, ox, oy = None, 0.0, 0.0
    else:
        zona, ox, oy = _offset(pasta_projeto)
    saida = {}
    for nome, lista in marcas.items():
        origens, direcoes, usados = [], [], []
        for m in lista:
            rec = next((r for r in recs if m['foto'] in r.shots), None)
            if rec is None:
                continue
            shot = rec.shots[m['foto']]
            cam = shot.camera
            px = of_features.normalized_image_coordinates(np.array([[m['x'], m['y']]], dtype=float), cam.width, cam.height)[0]
            b = cam.pixel_bearing(px)
            R = shot.pose.get_rotation_matrix()
            origens.append(shot.pose.get_origin())
            direcoes.append(R.T.dot(b) / np.linalg.norm(b))
            usados.append((shot, px))
        if len(origens) < 2:
            continue
        # ponto mais próximo de todos os raios: sum (I - d d^T) (X - o) = 0
        A = np.zeros((3, 3))
        bvec = np.zeros(3)
        for o, d in zip(origens, direcoes):
            P = np.eye(3) - np.outer(d, d)
            A += P
            bvec += P.dot(o)
        X = np.linalg.solve(A, bvec)
        res = []
        for shot, px in usados:
            proj = shot.project(X)
            res.append(float(np.linalg.norm(proj - px)) * max(shot.camera.width, shot.camera.height))
        # ângulo máximo entre os raios: com fotos vizinhas da mesma faixa os raios são quase paralelos
        # e a altitude fica mal determinada (base/altura pequena)
        ang = max(math.degrees(math.acos(min(1.0, abs(float(np.dot(a, b))))))
                  for i, a in enumerate(direcoes) for b in direcoes[i + 1:])
        comum = {'fotos': len(origens), 'residuo_px': float(np.sqrt(np.mean(np.square(res)))), 'angulo': ang}
        if referencia_lla:
            lat, lon, alt = geo.lla_from_topocentric(X[0], X[1], X[2], ref['latitude'], ref['longitude'], ref['altitude'])
            saida[nome] = dict(comum, E=float(lon), N=float(lat), Z=float(alt), epsg=4326)
        else:
            saida[nome] = dict(comum, E=float(X[0] + ox), N=float(X[1] + oy), Z=float(X[2]), epsg=_epsg_utm_wgs84(zona))
    return saida


def discrepancias(pontos, triangulados, epsg_pontos):
    """Discrepâncias (modelo - campo) no sistema dos pontos medidos em campo."""
    from pyproj import Transformer
    saida = {}
    trs = {}
    for p in pontos:
        t = triangulados.get(p['nome'])
        if not t:
            continue
        if t['epsg'] not in trs:
            trs[t['epsg']] = Transformer.from_crs('EPSG:%d' % t['epsg'], 'EPSG:%d' % epsg_pontos, always_xy=True)
        E, N = trs[t['epsg']].transform(t['E'], t['N'])
        saida[p['nome']] = {'papel': p['papel'], 'E': E, 'N': N, 'H': t['Z'], 'dE': E - p['E'], 'dN': N - p['N'],
                            'dH': t['Z'] - p['H'], 'fotos': t['fotos'], 'residuo_px': t['residuo_px'], 'angulo': t['angulo'],
                            'campo': (p['E'], p['N'])}
    return saida


# ---------------------------------------------------------------- avaliação pelas normas

def _emq(v):
    v = np.asarray(v, float)
    return float(np.sqrt(np.mean(v ** 2))) if len(v) else None


def classe_pec(erros, limites, fator):
    """Classe atingida: 90% dos erros até o PEC e EMQ até o EP (ET-CQDG). Erros em módulo."""
    if not len(erros):
        return None
    emq = _emq(erros)
    for nome, pec, ep in limites:
        if emq <= ep * fator and np.mean(np.abs(erros) <= pec * fator) >= 0.9:
            return nome
    return 'não atende'


def classificar_pec(erros_plani, erros_alti):
    plani = [(s, classe_pec(erros_plani, PEC_PLANI, s / 1000.0)) for s in ESCALAS]
    alti = [(eq, classe_pec(erros_alti, PEC_ALTI, eq)) for eq in EQUIDISTANCIAS] if len(erros_alti) else []
    return plani, alti


def teste_tendencia(v, alfa=ALFA_TENDENCIA):
    """t de Student para média zero (bilateral). Devolve (media, t, t_critico, tem_tendencia)."""
    v = np.asarray(v, float)
    n = len(v)
    if n < 3:
        return None
    from scipy import stats
    media, s = float(v.mean()), float(v.std(ddof=1))
    if s == 0:
        return media, float('inf') if media else 0.0, None, bool(media)
    t = media / (s / math.sqrt(n))
    tc = float(stats.t.ppf(1 - alfa / 2, n - 1))
    return media, float(t), tc, abs(t) > tc


def anomalos(d, alfa=0.05, piso=0.01):
    """Pontos cuja discrepância destoa dos demais, por componente (E, N, H).

    Cada ponto é comparado com os outros: t = (x - média dos outros) / (desvio dos outros * sqrt(1 + 1/(n-1))),
    que segue uma t de Student com n-2 graus de liberdade. Como são 3 componentes x n pontos testes, o nível é
    dividido pelo número de testes (Bonferroni): a chance de acusar um ponto bom em todo o conjunto fica em
    `alfa` (5%). Com o critério simples de "3 desvios-padrão" um conjunto de 12 pontos normais já tinha chance
    alta de alarme falso. `piso` (m) evita dividir por um desvio quase nulo quando os outros pontos coincidem."""
    nomes = list(d)
    n = len(nomes)
    if n < 4:
        return []
    from scipy import stats
    critico = float(stats.t.ppf(1 - alfa / (2 * 3 * n), n - 2))
    fora = set()
    for comp in ('dE', 'dN', 'dH'):
        v = np.array([d[k][comp] for k in nomes], float)
        for i, nome in enumerate(nomes):
            outros = np.delete(v, i)
            desvio = max(float(outros.std(ddof=1)), piso)
            if abs(v[i] - outros.mean()) / (desvio * math.sqrt(1 + 1 / (n - 1))) > critico:
                fora.add(nome)
    return sorted(fora)


def distribuicao(d, limites=None):
    """Pontos por quadrante da área (a prática recomenda pontos em todos os quadrantes)."""
    if not d:
        return None
    xs = np.array([v['campo'][0] for v in d.values()])
    ys = np.array([v['campo'][1] for v in d.values()])
    cx, cy = (limites if limites else (float(np.median(xs)), float(np.median(ys))))
    quad = {'NO': 0, 'NE': 0, 'SO': 0, 'SE': 0}
    for x, y in zip(xs, ys):
        quad[('N' if y >= cy else 'S') + ('E' if x >= cx else 'O')] += 1
    return quad


def avaliar(d, centro_area=None, papel='checagem'):
    """Avaliação completa de um conjunto de discrepâncias (só os pontos do papel pedido)."""
    sel = {n: v for n, v in d.items() if v['papel'] == papel}
    if not sel:
        return None
    dE = np.array([v['dE'] for v in sel.values()])
    dN = np.array([v['dN'] for v in sel.values()])
    dH = np.array([v['dH'] for v in sel.values()])
    plani = np.hypot(dE, dN)
    fora = anomalos(sel)
    n = len(sel)
    res = {
        'papel': papel, 'n': n, 'pontos': sorted(sel),
        'media': {'E': float(dE.mean()), 'N': float(dN.mean()), 'H': float(dH.mean())},
        'desvio': {k: (float(v.std(ddof=1)) if n > 1 else None) for k, v in (('E', dE), ('N', dN), ('H', dH))},
        'emq': {'E': _emq(dE), 'N': _emq(dN), 'H': _emq(dH), 'plani': _emq(plani)},
        'ce90': float(np.percentile(plani, 90)), 'le90': float(np.percentile(np.abs(dH), 90)),
        'tendencia': {k: teste_tendencia(v) for k, v in (('E', dE), ('N', dN), ('H', dH))},
        'anomalos': fora,
        'distribuicao': distribuicao(sel, centro_area),
    }
    res['pec_plani'], res['pec_alti'] = classificar_pec(plani, np.abs(dH))
    sem = {k: v for k, v in sel.items() if k not in fora}
    if fora and len(sem) >= 3:
        pl = np.hypot([v['dE'] for v in sem.values()], [v['dN'] for v in sem.values()])
        res['pec_sem_anomalos'] = classificar_pec(pl, np.abs([v['dH'] for v in sem.values()]))
        res['emq_sem_anomalos'] = {'plani': _emq(pl), 'H': _emq([v['dH'] for v in sem.values()])}
    res['conclusivo'] = papel == 'checagem' and n >= AMOSTRA_MINIMA
    res['observacoes'] = observacoes(res)
    return res


def observacoes(r):
    """Conformidades e não conformidades em linguagem direta."""
    obs = []
    if r['papel'] != 'checagem':
        obs.append(('nao', 'Pontos usados no ajuste não são independentes: o resultado mostra o resíduo do ajuste, não a exatidão '
                           'do produto. A ET-CQDG exige pontos de checagem que não participaram do processamento.'))
    if r['n'] < AMOSTRA_MINIMA:
        obs.append(('aviso', 'Amostra de %d ponto(s): a classificação PEC-PCD é indicativa. Para uma avaliação formal use '
                             '%d pontos de checagem ou mais, conforme o tamanho do produto.' % (r['n'], AMOSTRA_MINIMA)))
    for comp, nome in (('E', 'Leste'), ('N', 'Norte'), ('H', 'altitude')):
        t = r['tendencia'].get(comp)
        if t and t[3]:
            obs.append(('nao', 'Tendência (erro sistemático) em %s: média %+.3f m, t = %.2f > %.2f (90%% de confiança). '
                               'Indica deslocamento do produto inteiro%s.' % (
                                   nome, t[0], abs(t[1]), t[2],
                                   ' — em altitude é típico de referência vertical diferente (elipsoidal × ortométrica) '
                                   'ou de poucos pontos de controle com peso vertical baixo' if comp == 'H' else '')))
    if r['anomalos']:
        obs.append(('nao', 'Discrepância anômala em %s: confira coordenada, croqui e marcação antes de concluir a análise.'
                           % ', '.join(r['anomalos'])))
    q = r.get('distribuicao') or {}
    vazios = [k for k, v in q.items() if v == 0]
    if vazios and r['n'] >= 4:
        obs.append(('aviso', 'Sem pontos no(s) quadrante(s) %s da área: a amostra não cobre a área toda.' % ', '.join(vazios)))
    if not any(o[0] == 'nao' for o in obs):
        obs.append(('ok', 'Sem tendência significativa nem discrepâncias anômalas.'))
    return obs


# ---------------------------------------------------------------- cálculo para a interface (processo separado)

ARQUIVO = 'studio_precisao.json'


def chave(pasta_projeto, estado):
    """Muda quando o ajuste ou os pontos/marcações mudam."""
    import hashlib
    rec = os.path.join(pasta_projeto, 'opensfm', 'reconstruction.topocentric.json')
    if not os.path.exists(rec):
        rec = os.path.join(pasta_projeto, 'opensfm', 'reconstruction.json')
    base = json.dumps([estado.get('epsg'), [(p['nome'], p['papel'], p['E'], p['N'], p['H']) for p in estado['pontos']],
                       estado.get('marcas')], sort_keys=True)
    return '%s|%s' % (os.path.getmtime(rec) if os.path.exists(rec) else 0, hashlib.sha1(base.encode('utf-8')).hexdigest())


def _sem_pontos_3d(caminho):
    """Lê a reconstrução sem a nuvem esparsa (milhões de pontos): para triangular só as câmeras importam."""
    with open(caminho, encoding='utf-8') as f:
        dados = json.load(f)
    for r in dados:
        r['points'] = {}
    return dados


def calcular(pasta_projeto):
    with open(os.path.join(pasta_projeto, 'studio.json'), encoding='utf-8') as f:
        estado = json.load(f)
    rec = os.path.join(pasta_projeto, 'opensfm', 'reconstruction.topocentric.json')
    ref = os.path.join(pasta_projeto, 'opensfm', 'reference_lla.json')
    dados = _sem_pontos_3d(rec)
    import tempfile
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as t:
        json.dump(dados, t)
        leve = t.name
    try:
        marcas = {k: v for k, v in estado['marcas'].items()
                  if any(p['nome'] == k and p['papel'] in ('controle', 'checagem') for p in estado['pontos'])}
        tri = triangular(pasta_projeto, marcas, leve, ref)
    finally:
        os.remove(leve)
    d = discrepancias(estado['pontos'], tri, estado['epsg'])
    todos = [p for p in estado['pontos'] if p['papel'] in ('controle', 'checagem')]
    centro = (float(np.median([p['E'] for p in todos])), float(np.median([p['N'] for p in todos]))) if todos else None
    saida = {'chave': chave(pasta_projeto, estado), 'calculado': __import__('time').time(),
             'discrepancias': {k: {kk: vv for kk, vv in v.items() if kk != 'campo'} for k, v in d.items()},
             'checagem': avaliar(d, centro, 'checagem'), 'controle': avaliar(d, centro, 'controle')}
    with open(os.path.join(pasta_projeto, ARQUIVO + '.tmp'), 'w', encoding='utf-8') as f:
        json.dump(saida, f, ensure_ascii=False, indent=1, default=lambda o: bool(o) if isinstance(o, np.bool_) else float(o))
    os.replace(os.path.join(pasta_projeto, ARQUIVO + '.tmp'), os.path.join(pasta_projeto, ARQUIVO))
    return saida


if __name__ == '__main__':
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app', 'SuperBuild', 'install',
                                    'bin', 'opensfm'))
    calcular(sys.argv[1])
