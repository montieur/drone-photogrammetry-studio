"""
Estimativa do tempo de processamento do ODM nesta máquina.

Modelo por etapa: segundos por foto (referência: foto de 20 MP, 14 processos em paralelo,
perfil Padrão), ajustado por perfil, resolução das fotos, processadores disponíveis e uso da GPU.
Cada processamento concluído grava os tempos reais em desempenho.json; a estimativa passa a
usar a razão real/modelo de cada etapa nesta máquina (mediana dos últimos processamentos).
Durante o processamento, a razão real/previsto das etapas já feitas corrige as que faltam.
"""
import json
import os
import statistics
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
DESEMPENHO = os.path.join(AQUI, 'desempenho.json')

ORDEM = ['dataset', 'split', 'merge', 'opensfm', 'openmvs', 'odm_filterpoints', 'odm_meshing', 'mvs_texturing',
         'odm_georeferencing', 'odm_dem', 'odm_orthophoto', 'odm_report', 'odm_postprocess', 'studio_pos']

# s por foto (20 MP, 14 processos, perfil Padrão) e custo fixo em s.
# Medidos num Ryzen 7 7735HS + RTX 4050: alinhamento com 96 fotos (DSPSIFT); demais etapas
# com 412 fotos de Mavic 3E (nuvem densa média, ortomosaico a 5 cm, MDS/MDT a 50 cm).
BASE = {
    'dataset': (0.20, 5), 'split': (0.0, 1), 'merge': (0.0, 1),
    'opensfm': (9.0, 20),
    'openmvs': (0.0, 20), 'odm_filterpoints': (0.15, 5), 'odm_meshing': (1.2, 10),  # openmvs: por megapixel de mapa de profundidade
    'mvs_texturing': (3.8, 10), 'odm_georeferencing': (0.25, 5), 'odm_dem': (0.10, 10),
    'odm_orthophoto': (0.25, 10), 'odm_report': (0.2, 10), 'odm_postprocess': (0.0, 2),
    'studio_pos': (0.08, 10),  # reamostragem de MDS/MDT e exportação da nuvem do solo
}
# SIFT na placa de vídeo: a extração fica ~10 min mais rápida, mas sai com ~26 mil pontos por
# foto (o DSPSIFT para em 10 mil); comparação e reconstrução ficam bem mais caras. Fator previsto
# para o alinhamento já com a comparação limitada a 4 tarefas (412 fotos: 12 h com 14 tarefas).
FATOR_SIFT_GPU = 2.8
PERFIL = {
    'rapido': {'opensfm': 0.45, 'openmvs': 0.0, 'odm_filterpoints': 0.3, 'odm_meshing': 0.5, 'mvs_texturing': 0.8, 'odm_dem': 0.5},
    'padrao': {},
    'alta': {'opensfm': 2.2, 'openmvs': 3.5, 'odm_filterpoints': 2.5, 'odm_meshing': 1.8, 'mvs_texturing': 1.4,
             'odm_georeferencing': 2.0, 'odm_dem': 2.0, 'odm_orthophoto': 1.2},
}
DEPENDE_MP = {'opensfm', 'openmvs', 'mvs_texturing', 'odm_orthophoto', 'odm_dem', 'odm_filterpoints', 'odm_meshing'}
DEPENDE_CPU = {'opensfm', 'odm_filterpoints', 'odm_meshing', 'mvs_texturing', 'odm_georeferencing', 'odm_dem', 'odm_orthophoto'}


def etapas_que_rodam(perfil, dsm, dtm):
    saida = [e for e in ORDEM if not (perfil == 'rapido' and e == 'openmvs')]
    if not dsm and not dtm:
        saida = [e for e in saida if e != 'odm_dem']
    return saida


ESCALA_NUVEM = {'medium': 0.125, 'high': 0.25, 'ultra': 0.5}
S_POR_MP_MAPA = 25.0  # nuvem densa: segundos por megapixel de mapa de profundidade, somado em todas as fotos


def mp_mapa(cfg):
    """Megapixels de um mapa de profundidade do ODM (opendm/utils.get_depthmap_resolution)."""
    w, h = cfg.get('w'), cfg.get('h')
    if not w or not h:  # registros antigos: só os megapixels (proporção 4:3)
        mp = max(cfg.get('mp') or 20, 1)
        w, h = (mp * 1e6 * 4 / 3) ** 0.5, (mp * 1e6 * 3 / 4) ** 0.5
    q = cfg.get('pc_quality') or ('high' if cfg.get('perfil') == 'alta' else 'medium')
    mult = 2 if w * h / 1e6 < 6 else (0.5 if w * h / 1e6 > 42 else 1)
    largura = min(max(w, h), max(320, int(max(w, h) * ESCALA_NUVEM[q] * mult)))
    return largura * (largura * min(w, h) / max(w, h)) / 1e6


def modelo(etapa, cfg):
    """Segundos previstos pelo modelo, sem a calibração da máquina."""
    por_foto, fixo = BASE[etapa]
    s = por_foto * PERFIL.get(cfg['perfil'], {}).get(etapa, 1.0) * cfg['fotos']
    if etapa == 'openmvs':
        # proporcional aos pixels dos mapas de profundidade; o perfil já está na qualidade da nuvem
        base = 0.0 if cfg['perfil'] == 'rapido' else S_POR_MP_MAPA * cfg['fotos'] * mp_mapa(cfg)
        return base * (1 if cfg.get('gpu', True) else 2.5) + fixo  # sem placa de vídeo a nuvem densa é bem mais lenta
    if etapa in DEPENDE_MP and etapa != 'openmvs':
        s *= max(cfg.get('mp') or 20, 1) / 20
    if etapa in DEPENDE_CPU:
        s *= (14 / max(cfg.get('conc') or 14, 1)) ** 0.85
    if etapa == 'opensfm' and cfg.get('gpu_extracao'):
        s *= FATOR_SIFT_GPU
    if etapa == 'mvs_texturing' and cfg.get('modelo_3d') is False:
        s *= 0.55  # só o modelo 2,5D do ortomosaico (o ODM texturiza dois)
    if etapa == 'odm_meshing' and cfg.get('modelo_3d') is False:
        s *= 0.6
    if etapa == 'odm_georeferencing' and cfg.get('pc_rectify'):
        s *= 3  # retificação do solo (processamentos antigos; hoje não é mais usada)
    if etapa == 'studio_pos' and cfg.get('mdt_csf'):
        s += 0.2 * cfg['fotos']  # solo com CSF + MDT por triangulação (412 fotos: ~80 s)
    if etapa == 'odm_dem':
        s *= (1 if cfg.get('dsm') else 0) + (1 if cfg.get('dtm') else 0)
    return s + fixo


def _historico():
    try:
        with open(DESEMPENHO, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def registrar(cfg, etapas_reais):
    """Guarda os tempos de um processamento concluído (chamado pelo executor)."""
    hist = _historico()
    hist.append(dict(cfg, data=time.time(), etapas={k: round(v, 1) for k, v in etapas_reais.items()}))
    tmp = DESEMPENHO + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(hist[-40:], f, ensure_ascii=False, indent=1)
    os.replace(tmp, DESEMPENHO)


def calibracao():
    """Fator real/modelo por etapa nesta máquina (mediana dos últimos 10 processamentos)."""
    razoes = {}
    for reg in _historico()[-10:]:
        for etapa, real in (reg.get('etapas') or {}).items():
            if etapa == 'opensfm' and not reg.get('conc_comparacao'):
                continue  # antes do limite na comparação de fotos: o alinhamento era muito mais lento
            if etapa in BASE:
                previsto = modelo(etapa, reg)
                if previsto > 15 and real > 0:
                    razoes.setdefault(etapa, []).append(real / previsto)
    fatores = {e: min(5.0, max(0.2, statistics.median(r))) for e, r in razoes.items()}
    todas = [x for r in razoes.values() for x in r]
    geral = min(5.0, max(0.2, statistics.median(todas))) if todas else 1.0
    return fatores, geral, len(_historico())


def estimar(cfg):
    """Tempo previsto antes de começar: {'total_s', 'etapas': [(etapa, s)], 'base'}."""
    fatores, geral, n = calibracao()
    etapas = [(e, modelo(e, cfg) * fatores.get(e, geral)) for e in etapas_que_rodam(cfg['perfil'], cfg.get('dsm'), cfg.get('dtm'))]
    return {'total_s': sum(s for _, s in etapas), 'etapas': etapas,
            'base': ('ajustada com %d processamento(s) desta máquina' % n) if n else 'estimativa inicial (fica mais precisa a cada processamento concluído)'}


def ao_vivo(cfg, status, agora=None):
    """Durante o processamento: previsão por etapa, tempo restante e horário de término."""
    agora = agora or time.time()
    prev = dict(estimar(cfg)['etapas'])
    vistas = status.get('etapas') or {}
    atual = status.get('etapa')
    ativo = status.get('estado') in ('preparando', 'rodando')
    # correção pelo que já aconteceu neste processamento
    razoes = [((v['fim'] - v['inicio']) / prev[e]) for e, v in vistas.items()
              if v.get('fim') and e in prev and prev[e] > 30 and e != atual]
    corr = min(4.0, max(0.3, statistics.median(razoes))) if razoes else 1.0
    restante = 0.0
    if ativo:
        ordem = [e for e in ORDEM if e in prev]
        idx = ordem.index(atual) if atual in ordem else -1
        if atual in prev and atual in vistas:
            gasto = agora - vistas[atual]['inicio']
            esperado = prev[atual] * corr
            restante += max(esperado - gasto, esperado * 0.05, gasto * 0.1 if gasto > esperado else 0)
        restante += sum(prev[e] * corr for e in ordem[idx + 1:])
    return {'previsto': {e: s * corr for e, s in prev.items()}, 'restante_s': restante if ativo else 0,
            'termino': agora + restante if ativo else None, 'correcao': corr}
