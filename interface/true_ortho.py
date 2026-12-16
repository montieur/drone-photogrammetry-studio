"""True ortho opcional, em um passo à parte, sobre um projeto já processado.

O ortomosaico do ODM é montado sobre uma malha 2,5D: nas paredes ela vira rampa e a foto é esticada
(derretimento). Aqui cada célula do ortomosaico escolhe a foto que realmente a enxerga:

  1. superfície = DSM do ODM, com as bordas dos prédios afiadas (só onde há prédio: nDSM alto, sem vegetação);
  2. visibilidade por z-buffer em cada foto, usando as poses ajustadas do OpenSfM;
  3. melhor foto = a mais próxima da vertical entre as que veem a célula;
  4. vazios pequenos são preenchidos pela vizinhança; os grandes (paredes que nenhuma lente alcança) ficam
     transparentes (alfa 0) e viram polígonos de "baixa confiança".

Não altera nenhum produto do ODM: grava em <projeto>/true_ortho/ ou <projeto>/true_ortho_hibrida/. Roda em subprocesso:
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
SUAVIZAR_DEGRAU_M = 0.20  # dentes de borda menores que isto são aparados
GANHO_COR = (0.75, 1.33)  # limites do ajuste de brilho por foto, em relação ao ortomosaico do ODM
SIGMA_COR_M = 1.5         # escala (m) do brilho que se acerta; abaixo disso a textura é da foto
SEM_ANGULO = 255          # valor do mapa de ângulo onde não há foto
DIF_COR_MAX = 40         # diferença média (níveis, 0-255) acima da qual a referência não vale para acertar o brilho
EQUALIZAR_COR = True
SUAVIZAR_BORDA = True
TOL_RETA_M = 0.35        # a borda de prédio do MDS ondula ~30 cm; curvas (caixa d'água, rotatória) desviam bem mais
RETA_MIN = 0.85           # fração dos pontos de um contorno que precisa estar a TOL_RETA_M das retas ajustadas
SUB = 4                  # subdivisão das células ao extrair o contorno de um prédio
BANDA_PREDIO_M = 0.8     # faixa junto ao contorno regular onde a cota é refeita (a rampa do MDS tem ~1 m)
VAZIO_FINO_M = 0.30       # vazio mais estreito que isto não é oclusão: é efeito do teste de visibilidade
BUFFER_DS = 2             # o z-buffer de cada foto tem células de BUFFER_DS x BUFFER_DS pixels
TOL_VISIVEL_M = 0.15      # profundidade a mais que ainda conta como "enxerga" ao escolher a foto
TOL_COSTURA_M = 0.5       # idem, ao devolver a célula para a foto dominante da vizinhança
DOMINANTE_LADO = 7        # janela (células) onde se procura a foto dominante
DOMINANTE_MIN = 0.5       # fração da janela que a foto precisa cobrir para ser a dominante
HALO_M = 2.0             # borda lida a mais em cada bloco para o afiamento e a visibilidade não terem emenda
ALTURA_VEGETACAO_HIBRIDA_M = 1.5  # só copas altas recebem a textura do ortomosaico ODM
EXG_VEGETACAO_HIBRIDA = 0.08
DOMINANCIA_VERDE_HIBRIDA = 0.02
HUE_VERDE_OPENCV = (20, 100)      # OpenCV usa H em 0..180; faixa de 10° a 50°
SAT_VERDE_OPENCV = 38             # saturação mínima em 0..255
BORDA_VEGETACAO_HIBRIDA_M = 0.32  # mistura suave para não criar contorno duro entre produtos
FONTE_ORTOMOSAICO_ODM = 65535     # sentinela do mapa fonte_foto.tif para células híbridas
INCLINACAO_FACHADA_GRAUS = 80.0   # superfícies mais verticais não têm representação planimétrica estável
SALTO_FACHADA_M = 2.0             # remove textura só onde há uma quebra real de altura, não em telhas inclinadas
MARGEM_PREDIO_FACHADA_M = 0.08    # alcance para associar a quebra vertical à massa do prédio
MARGEM_VEGETACAO_FACHADA_M = 0.08 # evita tratar como fachada a borda de copas junto a telhados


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


def contorno_retilineo(pts, janela, trecho_min, tol, diag=None):
    """Regulariza um contorno fechado e denso (N x 2, x e y em células): lados na orientação dominante e em ângulo
    reto, cada lado na posição mediana dos seus pontos, cantos nas interseções.
    `janela` (células) é o alcance da tangente; trechos retos com menos de `trecho_min` células (cantos
    arredondados do MDS, degraus pequenos) não formam lado. Só aceita o contorno se pelo menos RETA_MIN dos pontos
    dos lados estiverem a até `tol` células da reta do lado. None se não for um polígono de lados retos."""
    n = len(pts)
    if n < 16:
        return None
    seg = np.hypot(*(np.roll(pts, -1, axis=0) - pts).T)
    passo = float(seg.mean())
    if passo <= 0:
        return None
    k = max(2, int(round(janela / passo)))
    tg = np.roll(pts, -k, axis=0) - np.roll(pts, k, axis=0)
    a = np.arctan2(tg[:, 1], tg[:, 0])
    th = np.arctan2(np.sin(4 * a).sum(), np.cos(4 * a).sum()) / 4
    c, s = np.cos(th), np.sin(th)
    rot = np.array([[c, s], [-s, c]])           # leva ao referencial do prédio (lados alinhados aos eixos)
    q = pts @ rot.T
    tq = tg @ rot.T
    tipo = (np.abs(tq[:, 0]) < np.abs(tq[:, 1])).astype(int)   # 0 = horizontal (y constante), 1 = vertical
    inicio = next((i for i in range(n) if tipo[i] != tipo[i - 1]), None)
    if inicio is None:
        return None
    ordem = (np.arange(n) + inicio) % n
    q, tipo, seg = q[ordem], tipo[ordem], seg[ordem]
    limites = [0] + [i for i in range(1, n) if tipo[i] != tipo[i - 1]] + [n]
    trechos = [(tipo[a0], a0, a1) for a0, a1 in zip(limites[:-1], limites[1:]) if seg[a0:a1].sum() >= trecho_min]
    fund = []                                    # trechos curtos descartados: os vizinhos de mesmo tipo se juntam
    for t, a0, a1 in trechos:
        if fund and fund[-1][0] == t:
            fund[-1][2].append((a0, a1))
        else:
            fund.append([t, 0, [(a0, a1)]])
    if len(fund) > 2 and fund[0][0] == fund[-1][0]:
        fund[0][2] += fund[-1][2]
        fund.pop()
    if diag is not None:
        diag['trechos'] = len(trechos)
        diag['lados'] = len(fund)
        diag['tamanhos'] = [round(float(seg[a0:a1].sum()), 1) for _, a0, a1 in trechos]
    if len(fund) < 4 or len(fund) % 2:
        return None
    pos = []
    perto = total = 0
    for t, _, partes in fund:
        v = np.concatenate([q[a0:a1, 1 - t] for a0, a1 in partes])   # y se horizontal (t=0), x se vertical
        med = float(np.median(v))
        pos.append((t, med))
        perto += int((np.abs(v - med) <= tol).sum())
        total += len(v)
    if diag is not None:
        diag['frac_reta'] = round(perto / max(total, 1), 3)
    if perto < RETA_MIN * total:                 # arcos (caixa d'água, curva) não viram retângulo
        return None
    vert = []
    for i, (t, p) in enumerate(pos):             # canto entre a linha anterior e esta
        t0, p0 = pos[i - 1]
        vert.append((p0, p) if t0 == 1 else (p, p0))   # (x, y)
    return np.array(vert) @ rot                    # volta ao referencial da imagem


def predios_retilineos(pred, ndsm, res, area_min_m2=4.0, iou_min=0.85, motivos=None):
    """Contorno regularizado de cada prédio de `pred`. Devolve (máscara dos regularizados, máscara dos aceitos).
    O limite do prédio é a meia altura da rampa do MDS (não os 2 m do nDSM), onde a borda de fato está.
    Prédio que encosta na borda da matriz, ou cujo contorno regular não cobre o original (IoU < iou_min),
    fica de fora: o chamador mantém o tratamento antigo nele."""
    import cv2
    from scipy import ndimage as ndi
    lab, n = ndi.label(pred)
    reg = np.zeros(pred.shape, np.uint8)
    aceito = np.zeros(pred.shape, bool)
    raio = max(1, int(round(1.0 / res)))
    for i, sl in enumerate(ndi.find_objects(lab), 1):
        r0, r1 = max(sl[0].start - raio - 1, 0), min(sl[0].stop + raio + 1, pred.shape[0])
        c0, c1 = max(sl[1].start - raio - 1, 0), min(sl[1].stop + raio + 1, pred.shape[1])
        comp = lab[r0:r1, c0:c1] == i
        def recusa(texto):                       # diagnóstico opcional: por que este prédio não foi regularizado
            if motivos is not None:
                motivos.append((i, texto))
        if comp.sum() * res * res < area_min_m2 or r0 == 0 or c0 == 0 or r1 == pred.shape[0] or c1 == pred.shape[1]:
            recusa('pequeno ou encosta na borda')
            continue
        miolo = ndi.binary_erosion(comp, iterations=max(1, raio // 2))
        h = float(np.median(ndsm[r0:r1, c0:c1][miolo])) if miolo.any() else 0.0
        meia = ndi.binary_dilation(comp, iterations=raio) & (ndsm[r0:r1, c0:c1] > max(1.0, 0.5 * h))
        lab2, n2 = ndi.label(meia)
        if not n2:
            continue
        meia = lab2 == (1 + int(np.argmax(ndi.sum(meia, lab2, range(1, n2 + 1)))))
        meia = ndi.binary_fill_holes(meia)
        # contorno numa grade 4x mais fina: o contorno de pixels fica a 1/8 de célula (e não a meia célula) do limite
        cont, _ = cv2.findContours(np.kron(meia, np.ones((SUB, SUB))).astype(np.uint8), cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_NONE)
        if not cont:
            continue
        cont = (max(cont, key=cv2.contourArea)[:, 0, :].astype(np.float64) + 0.5) / SUB - 0.5
        diag = {} if motivos is not None else None
        poly = contorno_retilineo(cont, janela=0.3 / res, trecho_min=0.8 / res, tol=TOL_RETA_M / res, diag=diag)
        if poly is None:
            recusa('contorno recusado %s (%d pontos)' % (diag, len(cont)))
            continue
        m = np.zeros(meia.shape, np.uint8)
        cv2.fillPoly(m, [np.round(poly * 16).astype(np.int32).reshape(-1, 1, 2)], 1, lineType=cv2.LINE_8, shift=4)
        m = m.astype(bool)
        uniao = (m | meia).sum()
        if uniao == 0 or (m & meia).sum() / uniao < iou_min:
            recusa('IoU %.2f' % ((m & meia).sum() / max(uniao, 1)))
            continue
        reg[r0:r1, c0:c1] |= m.astype(np.uint8)
        aceito[r0:r1, c0:c1] |= ndi.binary_dilation(comp, iterations=raio)
    return reg.astype(bool), aceito


def mascara_fachadas(z, ndsm, exg, area, res,
                     inclinacao_min=INCLINACAO_FACHADA_GRAUS,
                     salto_min=SALTO_FACHADA_M,
                     margem_predio_m=MARGEM_PREDIO_FACHADA_M):
    """Marca quebras quase verticais de edifícios para deixá-las sem dado, em vez de esticar textura de parede.

    Uma ortofoto nadiral não representa uma fachada vertical como uma superfície planimétrica. A máscara exige
    simultaneamente inclinação alta, salto local de altura e uma vizinhança classificada como prédio. A borda
    de vegetação ExG é excluída com uma pequena margem, pois copas junto a telhados também podem ter quebras
    abruptas no MDS. A margem associa a quebra à massa do prédio; não aumenta a largura do NoData.
    """
    from scipy import ndimage as ndi
    vazia = np.zeros(z.shape, dtype=bool)
    pred = mascara_predios(ndsm, exg, res)
    if not pred.any():
        return vazia
    z_suave = ndi.gaussian_filter(z, sigma=1.0)
    dz_y, dz_x = np.gradient(z_suave, max(float(res), 1e-6), max(float(res), 1e-6))
    inclinacao = np.degrees(np.arctan(np.hypot(dz_x, dz_y)))
    salto = ndi.maximum_filter(z, size=3) - ndi.minimum_filter(z, size=3)
    borda_vertical = (inclinacao >= inclinacao_min) & (salto >= salto_min)
    raio = max(1, int(np.ceil(float(margem_predio_m) / max(float(res), 1e-6))))
    perto_predio = ndi.binary_dilation(pred, iterations=raio)
    raio_veg = max(1, int(np.ceil(MARGEM_VEGETACAO_FACHADA_M / max(float(res), 1e-6))))
    vegetacao = ndi.binary_opening(exg > EXG_VEGETACAO_HIBRIDA, iterations=2)
    perto_vegetacao = ndi.binary_dilation(vegetacao, iterations=raio_veg)
    return borda_vertical & perto_predio & ~perto_vegetacao & area


def degrau_retilineo(z0, reg, res, banda_m=BANDA_PREDIO_M):
    """Z com o degrau do prédio exatamente no contorno regular: dentro da faixa junto a ele, o lado de dentro
    recebe a cota do telhado mais próximo e o de fora a do chão mais próximo. Longe da borda, nada muda."""
    from scipy import ndimage as ndi
    banda = max(2.0, banda_m / res)
    d_in = ndi.distance_transform_edt(reg)
    d_out = ndi.distance_transform_edt(~reg)
    miolo = reg & (d_in > banda)
    fora = ~reg & (d_out > banda)
    z = z0.copy()
    if miolo.any():
        idx = ndi.distance_transform_edt(~miolo, return_distances=False, return_indices=True)
        z = np.where(reg & ~miolo, z0[idx[0], idx[1]], z)
    if fora.any():
        idx = ndi.distance_transform_edt(~fora, return_distances=False, return_indices=True)
        z = np.where(~reg & (d_out <= banda), z0[idx[0], idx[1]], z)
    return z


def suavizar_degrau(z, res, raio_m=SUAVIZAR_DEGRAU_M, salto=SALTO_BORDA_M):
    """Tira o serrilhado do degrau de altura (o afiamento deixa dentes de 10-30 cm na borda de prédio, que a foto
    desenha como dentes e pontinhos): o lado alto/baixo de cada célula da borda é decidido por maioria numa janela de
    raio `raio_m`, o que apara dentes menores que isso e mantém retas as bordas retas. Só mexe onde há degrau."""
    from scipy import ndimage as ndi
    r = max(1, int(round(0.5 / res)))
    yy, xx = np.ogrid[-r:r + 1, -r:r + 1]
    fp = (xx ** 2 + yy ** 2) <= r ** 2
    dil, ero = ndi.grey_dilation(z, footprint=fp), ndi.grey_erosion(z, footprint=fp)
    borda = (dil - ero) > salto
    if not borda.any():
        return z
    alto = (z > 0.5 * (dil + ero)).astype(np.float32)
    k = max(1, int(round(raio_m / res)))
    alto = ndi.uniform_filter(alto, size=2 * k + 1, mode='nearest') > 0.5
    return np.where(borda, np.where(alto, dil, ero), z)


def equalizar_cor(img, ref, validos, sigma_px, limites=GANHO_COR, rejeitar=DIF_COR_MAX):
    """Leva o brilho de baixa frequência de `img` (H x W x 3, uint8) ao de `ref` (H x W x 3, 0..1), por canal: o ganho é a
    razão entre as duas imagens suavizadas (só células válidas), limitado a `limites`. A nitidez continua sendo da foto
    escolhida, e fotos expostas de modo diferente deixam de formar degraus. Células inválidas não entram nas médias."""
    import cv2
    v = validos.astype(np.float32)
    if v.sum() < 16:
        return img
    # a razão varia devagar: calcula numa grade reduzida (sigma/4) e amplia
    f = 4
    h, w = v.shape
    pequeno = (max(1, h // f), max(1, w // f))
    s = max(1.0, sigma_px / f)

    def reduzir(x):
        return cv2.resize(x, pequeno[::-1], interpolation=cv2.INTER_AREA)
    vp = reduzir(v)
    f1 = np.maximum(vp, 1e-3)[..., None]
    A = np.dstack([reduzir(img[:, :, c].astype(np.float32) * v) for c in range(3)]) / f1
    R = np.dstack([reduzir(ref[:, :, c].astype(np.float32) * 255.0 * v) for c in range(3)]) / f1
    # onde a foto e a referência divergem muito (copas de árvore, objetos que o ODM borrou ou moveu) a razão não
    # mede exposição: essas células ficam fora e o ganho vem da vizinhança
    dif = cv2.GaussianBlur(np.abs(A - R).mean(axis=2), (0, 0), max(0.7, s / 6))
    ok = ((vp > 0.5) & (dif < rejeitar)).astype(np.float32)
    den = cv2.GaussianBlur(ok, (0, 0), s)
    out = img.astype(np.float32)
    for c in range(3):
        na = cv2.GaussianBlur(A[:, :, c] * ok, (0, 0), s)
        nr = cv2.GaussianBlur(R[:, :, c] * ok, (0, 0), s)
        ganho = np.where(den > 0.02, (nr + 1.0) / (na + 1.0), 1.0)
        ganho = np.clip(ganho, limites[0], limites[1]).astype(np.float32)
        out[:, :, c] *= cv2.resize(ganho, (w, h), interpolation=cv2.INTER_LINEAR)
    return np.clip(out, 0, 255).astype(np.uint8)


def mascara_vegetacao_hibrida(ndsm, exg, rgb, area, res,
                              altura_min=ALTURA_VEGETACAO_HIBRIDA_M,
                              exg_min=EXG_VEGETACAO_HIBRIDA):
    """Marca copas altas por altura e cor verde; objetos cianos/azuis e telhados ficam de fora."""
    from scipy import ndimage as ndi
    import cv2
    rgb = np.asarray(rgb, dtype=np.float32)
    if rgb.shape != (3,) + ndsm.shape:
        raise ValueError('rgb deve ter forma (3, linhas, colunas), na ordem R,G,B e escala 0..1')
    diferenca_verde = rgb[1] - np.maximum(rgb[0], rgb[2])
    bgr8 = np.ascontiguousarray(np.moveaxis(rgb[::-1], 0, 2) * 255.0).clip(0, 255).astype(np.uint8)
    hsv = cv2.cvtColor(bgr8, cv2.COLOR_BGR2HSV)
    hue_ok = (hsv[:, :, 0] >= HUE_VERDE_OPENCV[0]) & (hsv[:, :, 0] <= HUE_VERDE_OPENCV[1])
    cor_verde = (exg > exg_min) & (diferenca_verde > DOMINANCIA_VERDE_HIBRIDA) & \
                hue_ok & (hsv[:, :, 1] >= SAT_VERDE_OPENCV)
    mascara = (ndsm >= altura_min) & cor_verde & area
    if not mascara.any():
        return mascara
    # Remove pontos verdes isolados e fecha falhas estreitas; as dimensões estão em metros, não em pixels fixos.
    raio_abertura = max(1, int(round(0.08 / res / 2)))
    raio_fechamento = max(1, int(round(0.16 / res / 2)))
    mascara = ndi.binary_opening(mascara, structure=np.ones((2 * raio_abertura + 1,) * 2, bool))
    mascara = ndi.binary_closing(mascara, structure=np.ones((2 * raio_fechamento + 1,) * 2, bool))
    return mascara & area


def misturar_vegetacao(img_bgr, referencia_bgr, mascara, res,
                       faixa_m=BORDA_VEGETACAO_HIBRIDA_M):
    """Usa ODM dentro das copas e desvanece só para fora da máscara; preserva o restante da geometria True Ortho."""
    from scipy import ndimage as ndi
    if not mascara.any():
        return img_bgr, np.zeros_like(mascara, dtype=bool), 0
    raio = max(1.0, float(faixa_m) / max(float(res), 1e-6))
    peso = mascara.astype(np.float32)
    distancia_externa = ndi.distance_transform_edt(~mascara)
    peso[~mascara] = np.clip(1.0 - distancia_externa[~mascara] / raio, 0.0, 1.0)
    saida = img_bgr.astype(np.float32) * (1.0 - peso[:, :, None]) + \
            referencia_bgr.astype(np.float32) * peso[:, :, None]
    aplicada = mascara | (distancia_externa < raio)
    return np.clip(saida, 0, 255).astype(np.uint8), aplicada, int(mascara.sum())


def superficie(z0, ndsm, exg, res, retilineo=False):
    """DSM com bordas de prédio afiadas, só na vizinhança (1 m) dos prédios. Com `retilineo`, onde o contorno do
    prédio puder ser regularizado (lados retos, cantos em ângulo reto), o degrau é posto nele; no resto vale o
    afiamento. Desligado por padrão: em dados reais (um voo real, janela de 150 m) o contorno que sai do MDS, que é
    um borrão de ~1 m, ficou a 0,5–1 m do telhado visível na ortofoto; só vale ligar com a borda ancorada na imagem."""
    from scipy import ndimage as ndi
    pred = mascara_predios(ndsm, exg, res)
    zona = ndi.binary_dilation(pred, iterations=max(1, int(1.0 / res)))
    if not zona.any():
        return z0
    z = np.where(zona, afiar(z0, max(2, int(round(RAIO_AFIAR_M / res)))), z0)
    if SUAVIZAR_BORDA:
        z = np.where(zona, suavizar_degrau(z, res), z)
    if retilineo and _tem_cv2():
        reg, aceito = predios_retilineos(pred, ndsm, res)
        if reg.any():
            z = np.where(aceito, degrau_retilineo(z0, reg, res), z)
    return z


def _tem_cv2():
    try:
        import cv2  # noqa: F401
    except ImportError:
        return False
    return True


def vazios_finos(vazio, res, largura_m=VAZIO_FINO_M):
    """Células de vazio que não pertencem a nenhum núcleo largo (>= largura_m): fiapos e 'pentes' junto a
    degraus, que o teste de visibilidade cria sem haver oclusão de verdade. A borda de cada vazio largo
    (a distância de metade da largura) continua sendo dele."""
    from scipy import ndimage as ndi
    r = max(1, int(round(largura_m / 2 / res)))
    nucleo = ndi.binary_opening(vazio, structure=np.ones((2 * r + 1, 2 * r + 1), bool))
    return vazio & ~ndi.binary_dilation(nucleo, iterations=r + 1)


def preencher_vazios(img, vazio, res, limite_m2=VAZIO_PEQUENO_M2, protegidos=None):
    """img: HxWx3 uint8; vazio: HxW bool. Preenche pela vizinhança os vazios pequenos (área < limite_m2) e os
    finos (largura < VAZIO_FINO_M), exceto em `protegidos`; devolve (img, vazio_restante, fracao_preenchida_do_total)."""
    from scipy import ndimage as ndi
    if not vazio.any():
        return img, vazio, 0.0
    lab, n = ndi.label(vazio)
    tam = ndi.sum(vazio, lab, range(1, n + 1))
    pequenos = np.isin(lab, 1 + np.where(tam * res * res < limite_m2)[0]) | vazios_finos(vazio, res)
    if protegidos is not None:
        protegidos = np.asarray(protegidos, dtype=bool)
        if protegidos.shape != vazio.shape:
            raise ValueError('protegidos precisa ter a mesma forma que vazio')
        pequenos &= ~protegidos
    if pequenos.any():
        import cv2  # só aqui: está no Python do ODM, e não é preciso para quem não preenche
        img = cv2.inpaint(np.ascontiguousarray(img), pequenos.astype(np.uint8) * 255, 4, cv2.INPAINT_TELEA)
    return img, vazio & ~pequenos, float(pequenos.sum()) / vazio.size


def fotos_dominantes(cam, lado=DOMINANTE_LADO, minimo=DOMINANTE_MIN, fracao_foto=0.005):
    """Para cada célula, a foto que cobre mais da metade da janela lado x lado ao redor (-1 se nenhuma).
    cam: índice da foto escolhida por célula (-1 = sem foto). Só fotos com mais de fracao_foto do bloco contam."""
    from scipy import ndimage as ndi
    dom = np.full(cam.shape, -1, np.int32)
    ids, n = np.unique(cam[cam >= 0], return_counts=True)
    for i, q in zip(ids, n):
        if q < fracao_foto * cam.size:
            continue
        dom[ndi.uniform_filter((cam == i).astype(np.float32), lado, mode='nearest') > minimo] = i
    return dom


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


def gravar_status(pasta, dados, arquivo=ARQ_STATUS):
    caminho = os.path.join(pasta, arquivo)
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


def _carregar_fotos(pasta):
    """(reconstruções, {nome: shot}) do OpenSfM; a ordem dos nomes é o índice de foto dos mapas de origem."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import precisao as pr
    from opensfm import io as of_io
    recs = of_io.reconstructions_from_json(pr._sem_pontos_3d(os.path.join(pasta, 'opensfm', 'reconstruction.topocentric.json')))
    return recs, {n: s for r in recs for n, s in r.shots.items()}


def _iniciar(pasta, epsg, fator, modo_vegetacao='padrao', fachada_transparente=False):
    import rasterio
    from pyproj import Transformer
    from scipy import ndimage as ndi  # noqa: F401

    ref = json.load(open(os.path.join(pasta, 'opensfm', 'reference_lla.json')))
    recs, shots = _carregar_fotos(pasta)
    _C['recs'] = recs  # as fotos (shots) pertencem à reconstrução: sem esta referência o objeto C++ é destruído
    _C['shots'] = shots
    _C['nomes'] = list(shots)
    _C['pasta'] = pasta
    _C['fator'] = fator
    _C['modo_vegetacao'] = modo_vegetacao
    _C['fachada_transparente'] = bool(fachada_transparente)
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


def _projetar(shot, pts):
    """Projeta os pontos na foto: u, v em pixels e vis(tol), o teste de visibilidade por z-buffer com
    tolerância de profundidade tol (m). None se nenhum ponto cai no quadro."""
    W_, H_ = shot.camera.width, shot.camera.height
    c = shot.pose.transform_many(pts)
    depth = c[:, 2]
    ok = depth > 1.0
    uv = np.zeros((len(pts), 2))
    uv[ok] = shot.camera.project_many(c[ok])
    m = max(W_, H_)
    u = uv[:, 0] * m + W_ / 2 - 0.5
    v = uv[:, 1] * m + H_ / 2 - 0.5
    ok &= (u >= 0) & (u < W_ - 1) & (v >= 0) & (v < H_ - 1)
    if not ok.any():
        return None
    ds = BUFFER_DS
    wb, hb = W_ // ds + 1, H_ // ds + 1
    k = (v[ok] // ds).astype(np.int64) * wb + (u[ok] // ds).astype(np.int64)
    zb = np.full(wb * hb, np.inf)
    np.minimum.at(zb, k, depth[ok])

    def vis(tol):
        r = np.zeros(len(pts), bool)
        r[ok] = depth[ok] <= zb[k] + tol
        return r
    return {'u': u, 'v': v, 'vis': vis}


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
        return (args['janela'], rgba, np.zeros((h, w), bool),
                {'celulas': 0, 'sem_foto': 0, 'sem_foto_sem_fachada': 0,
                 'preenchido': 0, 'pixels_hibridos': 0, 'fachada_transparente': 0},
                np.zeros((h, w), np.uint16), np.full((h, w), SEM_ANGULO, np.uint8))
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
        pr = _projetar(s, pts)
        if pr is None:
            continue
        u, v = pr['u'], pr['v']
        vis = pr['vis'](TOL_VISIVEL_M)
        o = s.pose.get_origin()
        dist = np.linalg.norm(pts - o, axis=1)
        score = ((o[2] - up) / np.maximum(dist, 1e-6)).astype(np.float32)
        sel = vis & (score > melhor)
        melhor[sel] = score[sel]
        cam[sel] = i
        pu[sel], pv[sel] = u[sel], v[sel]
    # Fachada transparente é opcional (desligada por padrão): cria contornos sem dado ao longo das paredes.
    fachada = mascara_fachadas(Z, ndsm, exg, area, res) if _C.get('fachada_transparente') else np.zeros(area.shape, bool)
    cam[fachada.ravel()] = -1
    # Costura espacial: a tolerância maior acomoda diferenças entre o MDS e o z-buffer, reduzindo fragmentos.
    # Como pode admitir pequena sobreposição, inspecione as bordas de oclusão em telhados e fachadas.
    dom = fotos_dominantes(cam.reshape(hh, ww)).ravel()
    for i in np.unique(dom[(dom >= 0) & (dom != cam) & (cam >= 0)]):
        pr = _projetar(_C['shots'][_C['nomes'][i]], pts)
        if pr is None:
            continue
        sel = (dom == i) & (cam != i) & (cam >= 0) & pr['vis'](TOL_COSTURA_M)
        cam[sel] = i
        pu[sel], pv[sel] = pr['u'][sel], pr['v'][sel]
    img = np.zeros((len(pts), 3), np.uint8)
    fonte = np.zeros(len(pts), np.uint16)               # foto de origem de cada célula (índice + 1; 0 = nenhuma)
    angulo = np.full(len(pts), SEM_ANGULO, np.uint8)    # ângulo da visada com a vertical (graus) na foto escolhida
    for i in np.unique(cam[cam >= 0]):
        sel = cam == i
        fonte[sel] = i + 1
        d = _C['shots'][_C['nomes'][i]].pose.get_origin() - pts[sel]
        angulo[sel] = np.round(np.degrees(np.arccos(np.clip(d[:, 2] / np.maximum(np.linalg.norm(d, axis=1), 1e-9), -1, 1)))).astype(np.uint8)
        foto = _foto(_C['nomes'][i])
        k = int(sel.sum())
        L = 1000
        linhas = (k + L - 1) // L
        mx, my = np.zeros(linhas * L, np.float32), np.zeros(linhas * L, np.float32)
        mx[:k], my[:k] = pu[sel], pv[sel]
        img[sel] = cv2.remap(foto, mx.reshape(linhas, L), my.reshape(linhas, L), cv2.INTER_LINEAR).reshape(-1, 3)[:k]
    img = img.reshape(hh, ww, 3)
    ref_bgr = None
    if EQUALIZAR_COR or _C.get('modo_vegetacao') == 'hibrido':
        ref_bgr = np.ascontiguousarray(np.moveaxis(rgb, 0, 2)[:, :, ::-1])
    if EQUALIZAR_COR:
        img = equalizar_cor(img, ref_bgr, (cam >= 0).reshape(hh, ww) & area, SIGMA_COR_M / res)
    mascara_hibrida = np.zeros((hh, ww), bool)
    mascara_aplicada_hibrida = np.zeros((hh, ww), bool)
    if _C.get('modo_vegetacao') == 'hibrido':
        mascara_hibrida = mascara_vegetacao_hibrida(ndsm, exg, rgb, area, res)
        mascara_hibrida &= (cam >= 0).reshape(hh, ww)
        referencia_odm = np.clip(ref_bgr * 255.0, 0, 255).astype(np.uint8)
        img, mascara_aplicada_hibrida, _ = misturar_vegetacao(img, referencia_odm, mascara_hibrida, res)
        mascara_aplicada_hibrida &= (cam >= 0).reshape(hh, ww) & area
    img = img[cortar]
    area = area[cortar]
    fachada_central = fachada[cortar]
    vazio = (cam < 0).reshape(hh, ww)[cortar] & area
    celulas = int(area.sum())
    sem_foto_sem_fachada = int((vazio & ~fachada_central).sum())
    img, vazio, fr = preencher_vazios(img, vazio, res, protegidos=fachada_central)
    alfa = (area & ~vazio).astype(np.uint8) * 255
    rgba = np.dstack([img[:, :, 2], img[:, :, 1], img[:, :, 0], alfa])  # BGR -> RGB
    mascara_saida = mascara_aplicada_hibrida[cortar]
    fonte_saida = fonte.reshape(hh, ww)[cortar].copy()
    angulo_saida = angulo.reshape(hh, ww)[cortar].copy()
    fachada_saida = fachada_central & area
    fonte_saida[mascara_saida] = FONTE_ORTOMOSAICO_ODM
    angulo_saida[mascara_saida] = SEM_ANGULO
    fonte_saida[fachada_saida] = 0
    angulo_saida[fachada_saida] = SEM_ANGULO
    return (args['janela'], rgba, vazio, {'celulas': celulas, 'sem_foto': int(vazio.sum()),
                                          'sem_foto_sem_fachada': sem_foto_sem_fachada,
                                          'preenchido': int(fr * vazio.size),
                                          'pixels_hibridos': int(mascara_saida.sum()),
                                          'fachada_transparente': int(fachada_saida.sum())},
            fonte_saida, angulo_saida)


# ---------------------------------------------------------------- orquestração
def executar(pasta, epsg, processos=3, fator=1, recorte=None, nome=None, modo_vegetacao='padrao',
             fachada_transparente=False):
    """recorte=(E_min, N_min, E_max, N_max) em coordenadas do projeto processa só essa janela, e nome dá a ela uma
    pasta (true_ortho_amostras/<nome>), um status e um arquivo de cancelamento próprios: o resultado do projeto
    inteiro não é tocado."""
    import multiprocessing as mp
    import rasterio
    from rasterio.transform import Affine
    if modo_vegetacao not in ('padrao', 'hibrido'):
        raise ValueError('modo_vegetacao deve ser padrao ou hibrido')
    t0 = time.time()
    sufixo = '_' + nome if nome else ('_hibrida' if modo_vegetacao == 'hibrido' else '')
    arq_status, arq_cancelar_nome = ARQ_STATUS.replace('.json', sufixo + '.json'), ARQ_CANCELAR + sufixo
    if nome:
        saida = os.path.join(pasta, 'true_ortho_amostras', nome)
    else:
        saida = os.path.join(pasta, 'true_ortho_hibrida' if modo_vegetacao == 'hibrido' else PASTA_SAIDA)
    os.makedirs(saida, exist_ok=True)
    arq_cancelar = os.path.join(pasta, arq_cancelar_nome)
    if os.path.exists(arq_cancelar):
        os.remove(arq_cancelar)
    status = {'estado': 'preparando', 'inicio': t0, 'blocos_total': 0, 'blocos_feitos': 0,
              'fator': fator, 'modo_vegetacao': modo_vegetacao}
    gravar_status(pasta, status, arq_status)
    with rasterio.open(os.path.join(pasta, 'odm_orthophoto', 'odm_orthophoto.tif')) as d:
        linhas, colunas = d.height // fator, d.width // fator
        res = d.res[0] * fator
        transform = Affine(res, 0, d.bounds.left, 0, -res, d.bounds.top)
    # a grade completa continua sendo a referência dos blocos (a borda de cada um lê vizinhança dela);
    # o recorte só escolhe quais células viram saída
    R0, C0, R1, C1 = 0, 0, linhas, colunas
    if recorte:
        e0, n0, e1, n1 = recorte
        C0, C1 = max(0, int((e0 - transform.c) / res)), min(colunas, int(np.ceil((e1 - transform.c) / res)))
        R0, R1 = max(0, int((transform.f - n1) / res)), min(linhas, int(np.ceil((transform.f - n0) / res)))
        if R1 <= R0 or C1 <= C0:
            raise ValueError('recorte fora da área do ortomosaico')
        transform = Affine(res, 0, transform.c + C0 * res, 0, -res, transform.f - R0 * res)
    lista = [{'janela': (R0 + r, C0 + c, h, w), 'linhas': linhas, 'colunas': colunas}
             for r, c, h, w in blocos(R1 - R0, C1 - C0, TAM_BLOCO)]
    status.update(estado='rodando', blocos_total=len(lista))
    gravar_status(pasta, status, arq_status)
    destino = os.path.join(saida, 'true_ortho.tif')
    linhas, colunas = R1 - R0, C1 - C0  # daqui em diante: tamanho da saída
    perfil = dict(driver='GTiff', width=colunas, height=linhas, count=4, dtype='uint8', crs='EPSG:%d' % epsg, transform=transform,
                  tiled=True, blockxsize=256, blockysize=256, compress='deflate', predictor=2, BIGTIFF='IF_SAFER',
                  photometric='RGB', alpha='YES')
    # máscara de baixa confiança em resolução reduzida (célula ~0,15 m) para virar polígono no fim
    red = max(1, int(round(0.15 / res)))
    mascara = np.zeros(((linhas + red - 1) // red, (colunas + red - 1) // red), bool)
    total = {'celulas': 0, 'sem_foto': 0, 'sem_foto_sem_fachada': 0, 'preenchido': 0,
             'pixels_hibridos': 0, 'fachada_transparente': 0}
    cancelado = False
    from rasterio.windows import Window
    # mapas de diagnóstico: de qual foto veio cada célula e com que ângulo ela foi vista (mesma grade do true ortho)
    perfil_f = dict(perfil, count=1, dtype='uint16', nodata=0, photometric='MINISRGB', alpha=None, predictor=2)
    perfil_a = dict(perfil, count=1, dtype='uint8', nodata=SEM_ANGULO, photometric='MINISRGB', alpha=None, predictor=2)
    for k in ('photometric', 'alpha'):
        perfil_f.pop(k), perfil_a.pop(k)
    with rasterio.open(destino + '.tmp', 'w', **perfil) as dst, \
            rasterio.open(os.path.join(saida, 'fonte_foto.tif.tmp'), 'w', **perfil_f) as dst_f, \
            rasterio.open(os.path.join(saida, 'angulo_foto.tif.tmp'), 'w', **perfil_a) as dst_a:
        ctx = mp.get_context('spawn')
        with ctx.Pool(processos, initializer=_iniciar,
                      initargs=(pasta, epsg, fator, modo_vegetacao, fachada_transparente)) as pool:
            for (r0, c0, h, w), rgba, vazio, est, fonte, angulo in pool.imap_unordered(_renderizar, lista):
                r0, c0 = r0 - R0, c0 - C0  # posição dentro da saída
                dst.write(np.moveaxis(rgba, 2, 0), window=Window(c0, r0, w, h))
                dst_f.write(fonte, 1, window=Window(c0, r0, w, h))
                dst_a.write(angulo, 1, window=Window(c0, r0, w, h))
                if vazio.any():
                    rr, cc = np.nonzero(vazio)
                    mascara[(r0 + rr) // red, (c0 + cc) // red] = True
                for k in total:
                    total[k] += est[k]
                status['pct_hibrido'] = 100.0 * total['pixels_hibridos'] / max(1, total['celulas'])
                status['pct_fachada'] = 100.0 * total['fachada_transparente'] / max(1, total['celulas'])
                status['blocos_feitos'] += 1
                status['decorrido'] = time.time() - t0
                gravar_status(pasta, status, arq_status)
                if os.path.exists(arq_cancelar):
                    cancelado = True
                    pool.terminate()
                    break
    if cancelado:
        for tmp in (destino, os.path.join(saida, 'fonte_foto.tif'), os.path.join(saida, 'angulo_foto.tif')):
            if os.path.exists(tmp + '.tmp'):
                os.remove(tmp + '.tmp')
        status.update(estado='cancelado', fim=time.time())
        gravar_status(pasta, status, arq_status)
        return status
    try:
        os.replace(destino + '.tmp', destino)
        for nome_mapa in ('fonte_foto.tif', 'angulo_foto.tif'):
            caminho = os.path.join(saida, nome_mapa)
            os.replace(caminho + '.tmp', caminho)
    except PermissionError as e:
        # no Windows o resultado anterior não pode ser trocado enquanto outro programa (QGIS) o mantém aberto;
        # o resultado novo, completo, continua em *.tmp: feche o arquivo antigo e rode de novo, ou renomeie os .tmp
        status.update(estado='erro', fim=time.time(), decorrido=time.time() - t0,
                      erro='o resultado anterior está aberto em outro programa; feche-o (QGIS) e conclua a troca dos '
                           'arquivos .tmp em %s: %s' % (saida, e))
        gravar_status(pasta, status, arq_status)
        return status
    with rasterio.open(destino, 'r+') as dst:
        tags = {'PROCESSAMENTO': 'True Ortho', 'MODO_VEGETACAO': modo_vegetacao,
                'FACHADA_VERTICAL': 'NoData' if fachada_transparente else 'textura da foto',
                'INCLINACAO_FACHADA_GRAUS': str(INCLINACAO_FACHADA_GRAUS),
                'SALTO_FACHADA_M': str(SALTO_FACHADA_M),
                'MARGEM_PREDIO_FACHADA_M': str(MARGEM_PREDIO_FACHADA_M)}
        if modo_vegetacao == 'hibrido':
            tags.update(ALTURA_MIN_VEGETACAO_M=str(ALTURA_VEGETACAO_HIBRIDA_M),
                        EXG_MIN_VEGETACAO=str(EXG_VEGETACAO_HIBRIDA),
                        DOMINANCIA_VERDE=str(DOMINANCIA_VERDE_HIBRIDA),
                        HUE_VERDE_OPENCV='%d-%d' % HUE_VERDE_OPENCV,
                        SAT_VERDE_MIN=str(SAT_VERDE_OPENCV),
                        TRANSICAO_M=str(BORDA_VEGETACAO_HIBRIDA_M),
                        TEXTURA_VEGETACAO='ortomosaico ODM')
        dst.update_tags(**tags)
        dst.build_overviews([2, 4, 8, 16], rasterio.enums.Resampling.average)
    for nome_mapa in ('fonte_foto.tif', 'angulo_foto.tif'):
        caminho = os.path.join(saida, nome_mapa)
        with rasterio.open(caminho, 'r+') as dst:
            dst.build_overviews([2, 4, 8, 16], rasterio.enums.Resampling.nearest)
    # índice -> nome da foto (o valor do mapa é índice + 1; 0 = célula sem foto)
    recs, shots = _carregar_fotos(pasta)
    with open(os.path.join(saida, 'fonte_foto.json'), 'w', encoding='utf-8') as f:
        fontes = {str(i + 1): n for i, n in enumerate(shots)}
        if modo_vegetacao == 'hibrido':
            fontes[str(FONTE_ORTOMOSAICO_ODM)] = 'ortomosaico ODM (vegetação híbrida)'
        json.dump(fontes, f, ensure_ascii=False)
    del recs
    poligonos = _poligonos(mascara, transform, red, epsg, os.path.join(saida, 'baixa_confianca.gpkg'))
    status.update(estado='concluido', fim=time.time(), decorrido=time.time() - t0, poligonos=poligonos,
                  celulas=total['celulas'],
                  pct_sem_foto=100.0 * total['sem_foto_sem_fachada'] / max(1, total['celulas']),
                  pct_fachada=100.0 * total['fachada_transparente'] / max(1, total['celulas']),
                  pct_preenchido=100.0 * total['preenchido'] / max(1, total['celulas']),
                  pixels_hibridos=total['pixels_hibridos'],
                  pct_hibrido=100.0 * total['pixels_hibridos'] / max(1, total['celulas']))
    gravar_status(pasta, status, arq_status)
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
    # opcionais: processos fator "Emin,Nmin,Emax,Nmax" nome modo_vegetacao
    executar(a[1], int(a[2]), int(a[3]) if len(a) > 3 else 3, int(a[4]) if len(a) > 4 else 1,
             tuple(float(v) for v in a[5].split(',')) if len(a) > 5 and a[5] != '-' else None,
             a[6] if len(a) > 6 and a[6] != '-' else None,
             a[7] if len(a) > 7 else 'padrao',
             len(a) > 8 and a[8] == 'fachada')
