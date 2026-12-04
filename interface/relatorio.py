"""
Relatório técnico do processamento fotogramétrico (PDF).

Gera figuras com matplotlib (voo, sobreposição, ortomosaico, MDS/MDT, resíduos, tempos) e
monta o PDF com fpdf2. Chamado pelo servidor da interface com um "contexto" já calculado,
para não depender do estado interno dele.
"""
import math
import os
import time

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from fpdf import FPDF  # noqa: E402
from matplotlib.colors import BoundaryNorm, LightSource, ListedColormap  # noqa: E402
from matplotlib.path import Path as MPath  # noqa: E402
from pyproj import Transformer  # noqa: E402

MARINHO = (15, 54, 87)
AZUL = (2, 156, 254)
CIANO = (40, 176, 229)
VERDE = (144, 236, 158)
CINZA = (85, 112, 137)
FONTES = os.path.join(os.path.dirname(matplotlib.__file__), 'mpl-data', 'fonts', 'ttf')

ETAPAS_NOMES = {
    'dataset': 'Carregando fotos', 'split': 'Dividindo o projeto', 'merge': 'Juntando partes',
    'opensfm': 'Alinhamento (aerotriangulação)', 'openmvs': 'Nuvem de pontos densa', 'odm_filterpoints': 'Filtragem da nuvem',
    'odm_meshing': 'Malha 3D', 'mvs_texturing': 'Texturização', 'odm_georeferencing': 'Georreferenciamento',
    'odm_dem': 'MDS/MDT', 'odm_orthophoto': 'Ortomosaico', 'odm_report': 'Relatório ODM', 'odm_postprocess': 'Finalização',
}

# PEC-PCD (ET-CQDG / Decreto 89.817): limites em mm na escala (planimetria) e fração da equidistância (altimetria)
PEC_PLANI = [('A', 0.28, 0.17), ('B', 0.5, 0.3), ('C', 0.8, 0.5), ('D', 1.0, 0.6)]
PEC_ALTI = [('A', 0.27, 0.17), ('B', 0.5, 0.33), ('C', 0.6, 0.4), ('D', 0.75, 0.5)]
ESCALAS = [500, 1000, 2000, 5000, 10000]
EQUIDISTANCIAS = [0.5, 1.0, 2.0, 5.0]

plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 9, 'axes.edgecolor': '#557089',
                     'axes.labelcolor': '#0f3657', 'xtick.color': '#557089', 'ytick.color': '#557089',
                     'axes.titlecolor': '#0f3657', 'axes.titleweight': 'bold'})


def _cor(rgb):
    return tuple(c / 255 for c in rgb)


def _dur(seg):
    if seg is None:
        return '—'
    seg = int(round(seg))
    h, m, s = seg // 3600, seg % 3600 // 60, seg % 60
    return '%d h %02d min' % (h, m) if h else ('%d min %02d s' % (m, s) if m else '%d s' % s)


def _fmt(v, d=2):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return '—'
    return ('{:,.%df}' % d).format(v).replace(',', 'X').replace('.', ',').replace('X', '.')


# ---------------------------------------------------------------- figuras

def _ler_raster(caminho, max_px=2000, bandas=None):
    import rasterio
    with rasterio.open(caminho) as ds:
        f = max(ds.width, ds.height) / max_px
        f = max(f, 1)
        forma = (int(ds.height / f), int(ds.width / f))
        bandas = bandas or list(range(1, ds.count + 1))
        dados = ds.read(bandas, out_shape=(len(bandas),) + forma, masked=True)
        b = ds.bounds
        return dados, (b.left, b.right, b.bottom, b.top), ds.crs, ds.nodata


def _eixos_coord(ax, titulo):
    ax.set_title(titulo, loc='left')
    ax.ticklabel_format(useOffset=False, style='plain')
    ax.tick_params(labelsize=7)
    for lab in ax.get_yticklabels():
        lab.set_rotation(90)
        lab.set_va('center')
    ax.set_xlabel('E (m)')
    ax.set_ylabel('N (m)')
    ax.set_aspect('equal')


def _barra_escala(ax, extensao):
    largura = extensao[1] - extensao[0]
    alvo = largura / 5
    passo = 10 ** math.floor(math.log10(alvo))
    tam = max(v * passo for v in (1, 2, 5) if v * passo <= alvo) if alvo >= passo else passo
    x0 = extensao[0] + largura * 0.05
    y0 = extensao[2] + (extensao[3] - extensao[2]) * 0.05
    ax.add_patch(plt.Rectangle((x0, y0), tam, (extensao[3] - extensao[2]) * 0.012, color='black'))
    ax.add_patch(plt.Rectangle((x0, y0), tam / 2, (extensao[3] - extensao[2]) * 0.012, color='white', ec='black', lw=0.5))
    ax.text(x0 + tam / 2, y0 + (extensao[3] - extensao[2]) * 0.025, '%g m' % tam, ha='center', va='bottom', fontsize=7,
            bbox=dict(fc='white', ec='none', alpha=0.7, pad=1))
    xn, yn = extensao[1] - largura * 0.06, extensao[3] - (extensao[3] - extensao[2]) * 0.14
    ax.annotate('N', xy=(xn, yn + (extensao[3] - extensao[2]) * 0.08), xytext=(xn, yn), ha='center', fontsize=9, fontweight='bold',
                arrowprops=dict(arrowstyle='-|>', color='black', lw=1.5))


def fig_voo(ctx, destino):
    fig, ax = plt.subplots(figsize=(7.2, 6.2))
    crs = ctx['crs_mapa']
    if ctx.get('orto'):
        dados, ext, _, _ = _ler_raster(ctx['orto'], 1600, [1, 2, 3])
        img = np.moveaxis(np.ma.filled(dados, 255).astype('uint8'), 0, -1)
        ax.imshow(img, extent=ext)
    tr = Transformer.from_crs('EPSG:4326', crs, always_xy=True)
    xs, ys = zip(*[tr.transform(lon, lat) for lat, lon, _ in ctx['centros']]) if ctx['centros'] else ([], [])
    usados = ctx.get('fotos_usadas_set')
    if usados is not None:
        cores = ['#029cfe' if n in usados else '#b8c4cf' for _, _, n in ctx['centros']]
    else:
        cores = '#029cfe'
    ax.scatter(xs, ys, s=6, c=cores, edgecolors='none', label='centro das fotos', zorder=3)
    if ctx.get('roi'):
        rx, ry = zip(*[tr.transform(lon, lat) for lat, lon in ctx['roi'] + [ctx['roi'][0]]])
        ax.plot(rx, ry, color='#0f3657', lw=1.6, ls='--', label='área de interesse', zorder=4)
    cores_papel = {'controle': '#28a745', 'checagem': '#ff8c00'}
    for papel, cor in cores_papel.items():
        pts = [p for p in ctx['estado']['pontos'] if p['papel'] == papel]
        if pts:
            px, py = zip(*[tr.transform(p['lon'], p['lat']) for p in pts])
            ax.scatter(px, py, marker='^', s=60, c=cor, edgecolors='black', linewidths=0.6, label='ponto de %s' % papel, zorder=5)
            for p, x, y in zip(pts, px, py):
                ax.annotate(p['nome'], (x, y), xytext=(4, 4), textcoords='offset points', fontsize=7, zorder=6,
                            bbox=dict(fc='white', ec='none', alpha=0.75, pad=0.8))
    _eixos_coord(ax, 'Voo, pontos de controle e área de interesse')
    ax.legend(loc='upper left', fontsize=7, framealpha=0.9)
    ext = ax.axis()
    _barra_escala(ax, (ext[0], ext[1], ext[2], ext[3]))
    fig.tight_layout()
    fig.savefig(destino, dpi=170)
    plt.close(fig)


def fig_sobreposicao(ctx, destino):
    """Número de fotos que enxergam cada ponto do terreno (a partir das pegadas das fotos usadas)."""
    pegadas = ctx['pegadas']  # lista de listas de (x, y) no CRS do mapa
    todos = np.concatenate([np.array(p) for p in pegadas])
    xmin, ymin = todos.min(axis=0)
    xmax, ymax = todos.max(axis=0)
    passo = max((xmax - xmin), (ymax - ymin)) / 350
    gx, gy = np.meshgrid(np.arange(xmin, xmax, passo) + passo / 2, np.arange(ymin, ymax, passo) + passo / 2)
    pts = np.column_stack([gx.ravel(), gy.ravel()])
    cont = np.zeros(len(pts), dtype=np.int32)
    for p in pegadas:
        caminho = MPath(np.array(p))
        bx0, by0 = np.min(p, axis=0)
        bx1, by1 = np.max(p, axis=0)
        sel = (pts[:, 0] >= bx0) & (pts[:, 0] <= bx1) & (pts[:, 1] >= by0) & (pts[:, 1] <= by1)
        cont[sel] += caminho.contains_points(pts[sel])
    grade = cont.reshape(gx.shape).astype(float)
    area_alvo = grade > 0
    if ctx.get('roi_xy'):
        dentro_roi = MPath(np.array(ctx['roi_xy'])).contains_points(pts).reshape(gx.shape)
        area_alvo = dentro_roi
    vals = grade[area_alvo]
    estat = {
        'media': float(vals.mean()) if vals.size else 0,
        'pct5': float((vals >= 5).mean() * 100) if vals.size else 0,
        'pct3': float((vals >= 3).mean() * 100) if vals.size else 0,
        'pct_menos2': float((vals < 2).mean() * 100) if vals.size else 0,
    }
    grade[grade == 0] = np.nan
    cmap = ListedColormap(['#d7191c', '#fdae61', '#ffffbf', '#a6d96a', '#1a9641', '#0b5d2e'])
    norm = BoundaryNorm([1, 2, 3, 4, 5, 9, 1000], cmap.N)
    fig, ax = plt.subplots(figsize=(7.2, 6.2))
    im = ax.imshow(grade, origin='lower', extent=(xmin, xmax, ymin, ymax), cmap=cmap, norm=norm, interpolation='nearest')
    if ctx.get('roi_xy'):
        rx, ry = zip(*(ctx['roi_xy'] + [ctx['roi_xy'][0]]))
        ax.plot(rx, ry, color='#0f3657', lw=1.6, ls='--')
    cb = fig.colorbar(im, ax=ax, shrink=0.75, ticks=[1.5, 2.5, 3.5, 4.5, 7, 500])
    cb.ax.set_yticklabels(['1', '2', '3', '4', '5 a 8', '9 ou mais'])
    cb.set_label('fotos que enxergam o ponto')
    _eixos_coord(ax, 'Sobreposição: número de fotos por ponto do terreno')
    fig.tight_layout()
    fig.savefig(destino, dpi=170)
    plt.close(fig)
    return estat


def fig_orto(caminho, destino, ctx):
    dados, ext, _, _ = _ler_raster(caminho, 2400, [1, 2, 3])
    img = np.moveaxis(np.ma.filled(dados, 255).astype('uint8'), 0, -1)
    fig, ax = plt.subplots(figsize=(7.2, 7.4))
    ax.imshow(img, extent=ext)
    tr = Transformer.from_crs('EPSG:4326', ctx['crs_mapa'], always_xy=True)
    for p in ctx['estado']['pontos']:
        if p['papel'] == 'ignorar':
            continue
        x, y = tr.transform(p['lon'], p['lat'])
        if ext[0] <= x <= ext[1] and ext[2] <= y <= ext[3]:
            ax.scatter([x], [y], marker='^', s=40, c='#28a745' if p['papel'] == 'controle' else '#ff8c00',
                       edgecolors='black', linewidths=0.5, zorder=5)
            ax.annotate(p['nome'], (x, y), xytext=(4, 4), textcoords='offset points', fontsize=6.5,
                        bbox=dict(fc='white', ec='none', alpha=0.75, pad=0.6))
    _eixos_coord(ax, 'Ortomosaico')
    _barra_escala(ax, ext)
    fig.tight_layout()
    fig.savefig(destino, dpi=200)
    plt.close(fig)


def fig_dem(caminho, destino, titulo):
    dados, ext, _, _ = _ler_raster(caminho, 1800, [1])
    z = dados[0].astype(float)
    if np.ma.isMaskedArray(z):
        z = z.filled(np.nan)
    validos = z[np.isfinite(z)]
    if validos.size == 0:
        return None
    vmin, vmax = np.percentile(validos, [1, 99])
    fig, ax = plt.subplots(figsize=(7.2, 6.4))
    dx = (ext[1] - ext[0]) / z.shape[1]
    ls = LightSource(azdeg=315, altdeg=45)
    zf = np.where(np.isfinite(z), z, np.nanmin(validos))
    cmap = plt.get_cmap('terrain')
    rgb = ls.shade(zf, cmap=cmap, vmin=vmin, vmax=vmax, blend_mode='soft', vert_exag=1.5, dx=dx, dy=dx)
    rgb[~np.isfinite(z)] = (1, 1, 1, 0)
    ax.imshow(rgb, extent=ext)
    sm = plt.cm.ScalarMappable(cmap=cmap, norm=plt.Normalize(vmin, vmax))
    cb = fig.colorbar(sm, ax=ax, shrink=0.75)
    cb.set_label('altitude (m)')
    _eixos_coord(ax, titulo)
    _barra_escala(ax, ext)
    fig.tight_layout()
    fig.savefig(destino, dpi=170)
    plt.close(fig)
    return {'min': float(np.nanmin(validos)), 'max': float(np.nanmax(validos)), 'media': float(np.nanmean(validos))}


def fig_residuos(checagem, papeis, destino):
    nomes = list(checagem)
    dE = np.array([checagem[n]['dE'] for n in nomes]) * 100
    dN = np.array([checagem[n]['dN'] for n in nomes]) * 100
    dH = np.array([checagem[n]['dH'] if checagem[n]['dH'] is not None else np.nan for n in nomes]) * 100
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(7.4, 3.6), gridspec_kw={'width_ratios': [1, 1.25]})
    lim = max(5, np.nanmax(np.abs(np.concatenate([dE, dN]))) * 1.3)
    rmse = math.sqrt(np.mean(dE ** 2 + dN ** 2))
    a1.add_patch(plt.Circle((0, 0), rmse, fill=False, ls='--', color='#029cfe'))
    a1.axhline(0, color='#ccd6df', lw=0.8)
    a1.axvline(0, color='#ccd6df', lw=0.8)
    cores = ['#28a745' if papeis.get(n) == 'controle' else '#ff8c00' for n in nomes]
    a1.scatter(dE, dN, c=cores, edgecolors='black', linewidths=0.5, zorder=3)
    for n, x, y in zip(nomes, dE, dN):
        a1.annotate(n, (x, y), xytext=(3, 3), textcoords='offset points', fontsize=6.5)
    a1.set_xlim(-lim, lim)
    a1.set_ylim(-lim, lim)
    a1.set_aspect('equal')
    a1.set_xlabel('erro em E (cm)')
    a1.set_ylabel('erro em N (cm)')
    a1.set_title('Erros planimétricos', loc='left')
    a1.text(0.02, 0.02, 'círculo = RMSE %.1f cm' % rmse, transform=a1.transAxes, fontsize=7, color='#029cfe')
    a2.bar(range(len(nomes)), np.nan_to_num(dH), color=cores, edgecolor='black', linewidth=0.5)
    a2.axhline(0, color='#557089', lw=0.8)
    a2.set_xticks(range(len(nomes)))
    a2.set_xticklabels(nomes, rotation=60, fontsize=7)
    a2.set_ylabel('erro em altitude (cm)')
    a2.set_title('Erros altimétricos', loc='left')
    fig.tight_layout()
    fig.savefig(destino, dpi=170)
    plt.close(fig)


def fig_etapas(etapas, destino):
    itens = [(ETAPAS_NOMES.get(k, k), (v.get('fim') or v['inicio']) - v['inicio']) for k, v in etapas.items() if v.get('inicio')]
    if not itens:
        return False
    itens.reverse()
    fig, ax = plt.subplots(figsize=(7.2, 0.35 * len(itens) + 0.9))
    nomes, durs = zip(*itens)
    ax.barh(nomes, [d / 60 for d in durs], color='#28b0e5')
    for i, d in enumerate(durs):
        ax.text(d / 60, i, '  ' + _dur(d), va='center', fontsize=7)
    ax.set_xlabel('minutos')
    ax.set_title('Tempo por etapa', loc='left')
    ax.margins(x=0.25)
    fig.tight_layout()
    fig.savefig(destino, dpi=170)
    plt.close(fig)
    return True


# ---------------------------------------------------------------- precisão (PEC-PCD)

def classificar_pec(erros_plani, erros_alti):
    """Classe PEC-PCD atingida por escala (planimetria) e por equidistância (altimetria)."""
    def classe(erros, limites, fator):
        if not erros:
            return None
        rms = math.sqrt(sum(e * e for e in erros) / len(erros))
        for nome, pec, ep in limites:
            lim_pec, lim_ep = pec * fator, ep * fator
            if rms <= lim_ep and sum(1 for e in erros if abs(e) <= lim_pec) / len(erros) >= 0.9:
                return nome
        return 'não atende'
    plani = [(s, classe(erros_plani, PEC_PLANI, s / 1000)) for s in ESCALAS]
    alti = [(eq, classe(erros_alti, PEC_ALTI, eq)) for eq in EQUIDISTANCIAS] if erros_alti else []
    return plani, alti


def _secao_precisao(pdf, prec):
    """Análise de precisão posicional pelos pontos triangulados (precisao.py), por conjunto de pontos."""
    disc = prec.get('discrepancias') or {}
    for chave, titulo in (('checagem', 'Precisão posicional — pontos de checagem (independentes)'),
                          ('controle', 'Resíduos do ajuste — pontos de controle')):
        a = prec.get(chave)
        if not a:
            if chave == 'checagem':
                pdf.subtitulo(titulo)
                pdf.paragrafo('Nenhum ponto de checagem foi marcado nas fotos: a exatidão do produto não foi avaliada de forma '
                              'independente, como exige a ET-CQDG. Os resíduos dos pontos de controle abaixo indicam a qualidade '
                              'do ajuste, não a exatidão final.', 8.5, CINZA)
            continue
        pdf.subtitulo('%s — %d ponto(s)%s' % (titulo, a['n'], '' if a.get('conclusivo') else ' (indicativo)'))
        linhas = []
        for n in a['pontos']:
            d = disc[n]
            linhas.append((n + (' *' if n in a['anomalos'] else ''), str(d['fotos']), '%s°' % _fmt(d['angulo'], 0),
                           _fmt(d['dE'] * 100, 1), _fmt(d['dN'] * 100, 1), _fmt(math.hypot(d['dE'], d['dN']) * 100, 1),
                           _fmt(d['dH'] * 100, 1)))
        t = a['tendencia']
        linhas.append(('__negrito__', 'Média', '', '', _fmt(a['media']['E'] * 100, 1), _fmt(a['media']['N'] * 100, 1), '',
                       _fmt(a['media']['H'] * 100, 1)))
        linhas.append(('__negrito__', 'EMQ', '', '', _fmt(a['emq']['E'] * 100, 1), _fmt(a['emq']['N'] * 100, 1),
                       _fmt(a['emq']['plani'] * 100, 1), _fmt(a['emq']['H'] * 100, 1)))
        pdf.tabela(['Ponto', 'Fotos', 'Ângulo', 'ΔE (cm)', 'ΔN (cm)', 'Plani (cm)', 'ΔH (cm)'], linhas,
                   [30, 16, 18, 28, 28, 30, 28], ['L', 'R', 'R', 'R', 'R', 'R', 'R'])
        pdf.paragrafo('CE90 %s cm · LE90 %s cm · pontos por quadrante: %s. Teste de tendência t de Student (90%%): E %s, N %s, H %s.%s' % (
            _fmt(a['ce90'] * 100, 1), _fmt(a['le90'] * 100, 1),
            ', '.join('%s %d' % kv for kv in (a.get('distribuicao') or {}).items()),
            *[('com tendência' if t.get(k) and t[k][3] else 'sem tendência') if t.get(k) else '—' for k in ('E', 'N', 'H')],
            ' * discrepância anômala.' if a['anomalos'] else ''), 8, CINZA)
        pdf.tabela(['PEC-PCD'] + ['1:%s' % _fmt(s, 0) for s, _ in a['pec_plani']],
                   [('Planimetria',) + tuple(c or '—' for _, c in a['pec_plani'])], [30] + [29.6] * len(a['pec_plani']),
                   ['L'] + ['C'] * len(a['pec_plani']))
        if a.get('pec_alti'):
            pdf.tabela(['Equidistância'] + ['%s m' % _fmt(e, 1) for e, _ in a['pec_alti']],
                       [('Altimetria',) + tuple(c or '—' for _, c in a['pec_alti'])], [30] + [37] * len(a['pec_alti']),
                       ['L'] + ['C'] * len(a['pec_alti']))
        if a.get('pec_sem_anomalos'):
            pdf.paragrafo('Sem os pontos anômalos: planimetria %s.' % ' · '.join(
                '1:%s %s' % (_fmt(s, 0), c) for s, c in a['pec_sem_anomalos'][0]), 8, CINZA)
        for tipo, txt in a['observacoes']:
            pdf.paragrafo(('✓ ' if tipo == 'ok' else '! ' if tipo == 'aviso' else '✗ ') + txt, 8,
                          (40, 120, 60) if tipo == 'ok' else (170, 110, 0) if tipo == 'aviso' else (190, 40, 40))
    pdf.paragrafo('Método: cada ponto marcado nas fotos é triangulado a partir das câmeras ajustadas no OpenSfM (interseção de raios '
                  'por mínimos quadrados, no referencial do ajuste). Classe PEC-PCD conforme Decreto 89.817/1984 e ET-CQDG: 90%% dos '
                  'pontos com erro até o PEC e EMQ até o EP; planimetria pela resultante E-N, altimetria pelo módulo de ΔH.', 7.5, CINZA)


# ---------------------------------------------------------------- PDF

class _PDF(FPDF):
    def __init__(self, titulo, logo):
        super().__init__('P', 'mm', 'A4')
        self.titulo = titulo
        self.logo = logo
        self.add_font('DejaVu', '', os.path.join(FONTES, 'DejaVuSans.ttf'))
        self.add_font('DejaVu', 'B', os.path.join(FONTES, 'DejaVuSans-Bold.ttf'))
        self.add_font('DejaVu', 'I', os.path.join(FONTES, 'DejaVuSans-Oblique.ttf'))
        self.set_auto_page_break(True, 18)
        self.set_margins(16, 22, 16)
        self.capa = True
        self.rodape = 'Drone Photogrammetry Studio · Relatório de processamento fotogramétrico'

    def header(self):
        if self.capa:
            return
        if self.logo:
            self.image(self.logo, 16, 8, h=7)
        self.set_font('DejaVu', '', 8)
        self.set_text_color(*CINZA)
        self.set_xy(80, 9)
        self.cell(114, 5, self.titulo, align='R')
        self.set_draw_color(*AZUL)
        self.set_line_width(0.6)
        self.line(16, 17, 194, 17)
        self.set_y(22)

    def footer(self):
        if self.capa:
            return
        self.set_y(-12)
        self.set_font('DejaVu', '', 7.5)
        self.set_text_color(*CINZA)
        self.cell(0, 5, '%s · página %d de {nb}' % (self.rodape, self.page_no()), align='C')

    def secao(self, texto):
        if self.get_y() > 240:
            self.add_page()
        self.ln(3)
        self.set_font('DejaVu', 'B', 13)
        self.set_text_color(*MARINHO)
        self.cell(0, 8, texto, new_x='LMARGIN', new_y='NEXT')
        self.set_fill_color(*CIANO)
        self.rect(16, self.get_y(), 24, 0.9, 'F')
        self.ln(4)

    def subtitulo(self, texto):
        self.set_font('DejaVu', 'B', 10)
        self.set_text_color(*MARINHO)
        self.cell(0, 6, texto, new_x='LMARGIN', new_y='NEXT')

    def paragrafo(self, texto, tam=9, cor=None):
        self.set_font('DejaVu', '', tam)
        self.set_text_color(*(cor or (40, 50, 60)))
        self.multi_cell(0, 4.6, texto, new_x='LMARGIN', new_y='NEXT')
        self.ln(1.5)

    def tabela(self, cab, linhas, larguras=None, alinhar=None, tam=8):
        larguras = larguras or [178 / len(cab)] * len(cab)
        alinhar = alinhar or ['L'] * len(cab)
        self.set_font('DejaVu', 'B', tam)
        self.set_fill_color(229, 244, 255)
        self.set_text_color(*MARINHO)
        self.set_draw_color(219, 229, 238)
        for c, w, a in zip(cab, larguras, alinhar):
            self.cell(w, 6, c, border='B', align=a, fill=True)
        self.ln()
        self.set_font('DejaVu', '', tam)
        self.set_text_color(40, 50, 60)
        for i, linha in enumerate(linhas):
            if self.get_y() > 272:
                self.add_page()
            negrito = isinstance(linha, tuple) and linha and linha[0] == '__negrito__'
            if negrito:
                linha = linha[1:]
                self.set_font('DejaVu', 'B', tam)
            for v, w, a in zip(linha, larguras, alinhar):
                self.cell(w, 5.4, str(v), border='B', align=a)
            self.ln()
            if negrito:
                self.set_font('DejaVu', '', tam)
        self.ln(2)

    def pares(self, itens, col=2):
        self.set_font('DejaVu', '', 8.5)
        larg = 178 / col
        for i in range(0, len(itens), col):
            y = self.get_y()
            for j, (k, v) in enumerate(itens[i:i + col]):
                self.set_xy(16 + j * larg, y)
                self.set_text_color(*CINZA)
                self.set_font('DejaVu', '', 7.5)
                self.cell(larg, 4, k)
                self.set_xy(16 + j * larg, y + 4)
                self.set_text_color(*MARINHO)
                self.set_font('DejaVu', 'B', 9.5)
                self.cell(larg, 5.5, str(v))
            self.set_y(y + 11)
        self.ln(1)

    def figura(self, caminho, largura=178, legenda=None):
        if not caminho or not os.path.exists(caminho):
            return
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None  # só lemos o tamanho; imagens enormes são tratadas abaixo
        with Image.open(caminho) as im:
            w, h = im.size
        if w * h > 40_000_000:
            # imagens gigantes (ex.: sobreposição do ODM quando o modelo saiu errado) travariam o PDF
            self.paragrafo('[Imagem %s omitida: %d × %d pixels é grande demais para o relatório.]' % (os.path.basename(caminho), w, h), 8, CINZA)
            return
        altura = largura * h / w
        if self.get_y() + altura > 278:
            self.add_page()
        x = 16 + (178 - largura) / 2
        self.image(caminho, x, self.get_y(), w=largura)
        self.set_y(self.get_y() + altura + 1)
        if legenda:
            self.set_font('DejaVu', 'I', 7.5)
            self.set_text_color(*CINZA)
            self.multi_cell(0, 4, legenda, align='C', new_x='LMARGIN', new_y='NEXT')
        self.ln(2)


def gerar(ctx, pasta_saida, logo):
    """ctx: dicionário montado pelo servidor (ver servidor.contexto_relatorio)."""
    os.makedirs(pasta_saida, exist_ok=True)
    fig = lambda nome: os.path.join(pasta_saida, nome)  # noqa: E731
    est = ctx['estado']
    st = ctx.get('status') or {}

    fig_voo(ctx, fig('01_voo.png'))
    sobre = fig_sobreposicao(ctx, fig('02_sobreposicao.png')) if ctx['pegadas'] else None
    tem_orto = bool(ctx.get('orto'))
    if tem_orto:
        fig_orto(ctx['orto'], fig('03_ortomosaico.png'), ctx)
    est_dsm = fig_dem(ctx['dsm'], fig('04_mds.png'), 'Modelo digital de superfície (MDS)') if ctx.get('dsm') else None
    est_dtm = fig_dem(ctx['dtm'], fig('05_mdt.png'), 'Modelo digital de terreno (MDT)') if ctx.get('dtm') else None
    checagem = est.get('checagem') or {}
    papeis = {p['nome']: p['papel'] for p in est['pontos']}
    if checagem:
        fig_residuos(checagem, papeis, fig('06_residuos.png'))
    tem_etapas = fig_etapas(st.get('etapas') or {}, fig('07_etapas.png'))

    pdf = _PDF('Relatório de processamento · %s' % ctx['projeto'], logo)
    pdf.alias_nb_pages()

    # capa
    pdf.add_page()
    pdf.set_fill_color(*MARINHO)
    pdf.rect(0, 0, 210, 297, 'F')
    pdf.set_fill_color(255, 255, 255)
    pdf.rect(0, 0, 210, 70, 'F')
    if logo:
        pdf.image(logo, 20, 22, h=24)
    for i, cor in enumerate((AZUL, CIANO, (108, 216, 182), VERDE)):
        pdf.set_fill_color(*cor)
        pdf.rect(i * 52.5, 70, 52.5, 3, 'F')
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(20, 110)
    pdf.set_font('DejaVu', 'B', 24)
    pdf.multi_cell(170, 11, 'Relatório de processamento\nfotogramétrico', new_x='LMARGIN', new_y='NEXT')
    pdf.set_x(20)
    pdf.set_font('DejaVu', '', 14)
    pdf.set_text_color(*VERDE)
    pdf.cell(170, 10, ctx['projeto'], new_x='LMARGIN', new_y='NEXT')
    pdf.set_text_color(220, 232, 242)
    pdf.set_font('DejaVu', '', 10)
    pdf.set_xy(20, 240)
    v = ctx['voo']
    tempo_proc = _dur(st['fim'] - st['inicio']) if st.get('fim') and st.get('inicio') else '—'
    linhas_capa = ['Data do voo: %s, das %s às %s (%s)' % (v.get('data', '—'), v.get('hora_inicio', '—'), v.get('hora_fim', '—'), _dur(v.get('duracao_s'))),
                   'Câmera: %s · %s fotos' % (v.get('camera') or '—', v.get('total') or '—'),
                   'Processamento: %s (%s)' % (time.strftime('%d/%m/%Y', time.localtime(st['inicio'])) if st.get('inicio') else '—', tempo_proc),
                   'OpenDroneMap %s · relatório gerado em %s' % (ctx.get('versao_odm', ''), time.strftime('%d/%m/%Y %H:%M'))]
    for l in linhas_capa:
        pdf.set_x(20)
        pdf.cell(170, 6, l, new_x='LMARGIN', new_y='NEXT')
    pdf.capa = False

    # 1. resumo
    pdf.add_page()
    pdf.secao('1. Resumo')
    res = ctx.get('resultados') or {}
    g0 = res.get('estat') or {}
    data_hora = lambda t: time.strftime('%d/%m/%Y %H:%M', time.localtime(t)) if t else '—'  # noqa: E731
    if res.get('alertas'):
        pdf.subtitulo('Alertas de qualidade')
        for a in res['alertas']:
            pdf.paragrafo('• ' + a, 9, (198, 40, 40))
    pdf.subtitulo('Voo')
    pdf.pares([
        ('Data do voo', v.get('data', '—')), ('Horário', 'das %s às %s' % (v.get('hora_inicio', '—'), v.get('hora_fim', '—'))),
        ('Duração do voo', _dur(v.get('duracao_s'))), ('Câmera', '%s (%s)' % (v.get('camera') or '—', v.get('resolucao') or '—')),
        ('Fotos', '%s (%s com GPS, %s oblíquas)' % (v.get('total'), v.get('com_gps'), v.get('obliquas'))),
        ('Altura de voo', '%s m (de %s a %s m)' % (_fmt(v.get('altura'), 0), _fmt(v.get('altura_min'), 0), _fmt(v.get('altura_max'), 0))),
        ('GSD estimado do voo', '%s cm/px' % _fmt(v.get('gsd'), 1)),
        ('Área de interesse', '%s ha' % _fmt(ctx.get('roi_ha'), 2) if ctx.get('roi') else 'voo inteiro'),
    ])
    pdf.subtitulo('Processamento')
    pdf.pares([
        ('Início', data_hora(st.get('inicio'))), ('Fim', data_hora(st.get('fim'))),
        ('Tempo de execução', _dur(st['fim'] - st['inicio']) if st.get('fim') and st.get('inicio') else '—'),
        ('Resultado', {'concluido': 'concluído', 'falhou': 'falhou', 'cancelado': 'cancelado', 'interrompido': 'interrompido'}.get(st.get('estado'), '—')
         + (' (retomado da etapa %s)' % st['retomada_de'] if st.get('retomada_de') else '')),
        ('Perfil', {'rapido': 'Rápido', 'padrao': 'Padrão', 'alta': 'Alta qualidade'}.get(st.get('perfil'), '—')),
        ('Fotos usadas', '%s de %s' % (st.get('fotos_usadas', v.get('total')), st.get('fotos_total', v.get('total')))),
        ('Fotos alinhadas', '%s de %s' % (g0.get('fotos_alinhadas'), g0.get('fotos_total')) if g0.get('fotos_alinhadas') is not None else '—'),
        ('Pontos de controle / marcações', '%d / %s' % (sum(1 for p in est['pontos'] if p['papel'] == 'controle' and p.get('na_roi') is not False),
                                                         st.get('gcp', 0))),
    ])
    pdf.subtitulo('Produtos')
    pdf.pares([
        ('Resolução do ortomosaico', '%s cm/px' % _fmt(res.get('gsd_cm'), 1) if res.get('gsd_cm') else '—'),
        ('Resolução MDS / MDT', '%s / %s cm/px' % (_fmt((ctx.get('res_dem') or {}).get('dsm'), 1), _fmt((ctx.get('res_dem') or {}).get('dtm'), 1))),
        ('Área do ortomosaico', '%s ha' % _fmt(ctx.get('area_orto_ha'), 2) if ctx.get('area_orto_ha') else '—'),
        ('Sistema de coordenadas', res.get('crs') or 'EPSG:%s' % est.get('epsg')),
        ('Software', 'OpenDroneMap %s (nativo, Windows)' % ctx.get('versao_odm', '')),
    ])
    pdf.paragrafo('Classificação da nuvem de pontos (solo = classe 2, usada no MDT): %s.' % (ctx.get('classificacao') or '—'), 8.5)
    rc = ctx.get('resumo_checagem')
    if rc:
        pdf.subtitulo('Precisão conferida')
        pdf.pares([('RMSE planimétrico', '%s cm' % _fmt(rc['rmse_planimetrico'] * 100, 1)),
                   ('RMSE altimétrico', '%s cm' % _fmt(rc['rmse_H'] * 100, 1) if rc.get('rmse_H') is not None else '—')])

    # 2. voo e cobertura
    pdf.secao('2. Voo e cobertura')
    pdf.paragrafo('Posição das fotos (pontos azuis%s), pontos de controle e área de interesse sobre o ortomosaico.'
                  % ('; em cinza as fotos não usadas por estarem fora da área de interesse' if ctx.get('fotos_usadas_set') is not None else ''))
    pdf.figura(fig('01_voo.png'), 165)
    if sobre:
        pdf.subtitulo('Sobreposição')
        pdf.paragrafo('Mapa calculado a partir da área de terreno vista por cada foto (posição GPS, altura, orientação e lente). '
                      'Para um bom ortomosaico recomenda-se que cada ponto seja visto por 5 fotos ou mais.')
        pdf.pares([('Média de fotos por ponto', _fmt(sobre['media'], 1)), ('Área com 5 ou mais fotos', '%s %%' % _fmt(sobre['pct5'], 1)),
                   ('Área com 3 ou mais fotos', '%s %%' % _fmt(sobre['pct3'], 1)), ('Área com menos de 2 fotos', '%s %%' % _fmt(sobre['pct_menos2'], 1))])
        pdf.figura(fig('02_sobreposicao.png'), 165)
    if ctx.get('overlap_odm'):
        pdf.subtitulo('Sobreposição calculada pelo ODM (após o alinhamento)')
        pdf.figura(ctx['overlap_odm'], 140)

    # 3. produtos
    pdf.add_page()
    pdf.secao('3. Produtos')
    if res.get('produtos'):
        pdf.tabela(['Produto', 'Arquivo', 'Tamanho'], [(p['nome'], p['caminho'], '%s MB' % _fmt(p['mb'], 1)) for p in res['produtos']],
                   [52, 100, 26], ['L', 'L', 'R'])
    if tem_orto:
        pdf.figura(fig('03_ortomosaico.png'), 170, 'Ortomosaico com os pontos de controle (verde) e de checagem (laranja).')
    if est_dsm:
        pdf.figura(fig('04_mds.png'), 165, 'MDS: altitudes de %s m a %s m (média %s m).' % (_fmt(est_dsm['min'], 1), _fmt(est_dsm['max'], 1), _fmt(est_dsm['media'], 1)))
    if est_dtm:
        pdf.figura(fig('05_mdt.png'), 165, 'MDT: altitudes de %s m a %s m (média %s m).' % (_fmt(est_dtm['min'], 1), _fmt(est_dtm['max'], 1), _fmt(est_dtm['media'], 1)))

    # 4. pontos de controle e precisão
    pdf.add_page()
    pdf.secao('4. Pontos de controle e precisão')
    if est['pontos']:
        linhas = []
        for p in est['pontos']:
            linhas.append((p['nome'], _fmt(p['E'], 3), _fmt(p['N'], 3), _fmt(p['H'], 3), p['papel'] + (' (fora da área)' if p.get('na_roi') is False else ''),
                           str(len(est['marcas'].get(p['nome'], []))),
                           '%s / %s' % (_fmt(p['prec_h'] * 100, 1) if p.get('prec_h') is not None else '—', _fmt(p['prec_v'] * 100, 1) if p.get('prec_v') is not None else '—')))
        pdf.tabela(['Ponto', 'E (m)', 'N (m)', 'H (m)', 'Uso', 'Fotos', 'Prec. H/V (cm)'], linhas,
                   [20, 30, 32, 22, 34, 14, 26], ['L', 'R', 'R', 'R', 'L', 'R', 'R'])
        pdf.paragrafo('Sistema de coordenadas dos pontos: EPSG:%s. Arquivo de origem: %s.' % (est.get('epsg'), est.get('arquivo_gcp') or '—'), 8, CINZA)
    else:
        pdf.paragrafo('Este processamento não usou pontos de controle: o georreferenciamento depende só do GPS do drone, com erro típico de alguns metros.')
    prec = ctx.get('precisao')
    if prec:
        _secao_precisao(pdf, prec)
    g = (ctx.get('resultados') or {}).get('estat') or {}
    if g.get('gcp_erro_medio') is not None:
        pdf.subtitulo('Ajuste do ODM nos pontos de controle')
        pdf.pares([('Erro médio', '%s cm' % _fmt(g['gcp_erro_medio'] * 100, 1)), ('CE90', '%s cm' % _fmt(g['gcp_ce90'] * 100, 1) if g.get('gcp_ce90') is not None else '—'),
                   ('LE90', '%s cm' % _fmt(g['gcp_le90'] * 100, 1) if g.get('gcp_le90') is not None else '—'),
                   ('Fotos alinhadas', '%s de %s' % (g.get('fotos_alinhadas'), g.get('fotos_total')))])
    if checagem:
        pdf.subtitulo('Conferência no ortomosaico e no MDS')
        linhas = []
        for n, c in checagem.items():
            linhas.append((n, papeis.get(n, ''), _fmt(c['dE'] * 100, 1), _fmt(c['dN'] * 100, 1), _fmt(math.hypot(c['dE'], c['dN']) * 100, 1),
                           _fmt(c['dH'] * 100, 1) if c['dH'] is not None else '—'))
        if rc:
            linhas.append(('__negrito__', 'RMSE (%d)' % rc['n'], '', _fmt(rc['rmse_E'] * 100, 1), _fmt(rc['rmse_N'] * 100, 1),
                           _fmt(rc['rmse_planimetrico'] * 100, 1), _fmt(rc['rmse_H'] * 100, 1) if rc.get('rmse_H') is not None else '—'))
        pdf.tabela(['Ponto', 'Uso', 'ΔE (cm)', 'ΔN (cm)', 'Resultante (cm)', 'ΔH (cm)'], linhas, [26, 30, 28, 28, 36, 30], ['L', 'L', 'R', 'R', 'R', 'R'])
        pdf.figura(fig('06_residuos.png'), 175)
        independentes = [n for n in checagem if papeis.get(n) == 'checagem']
        base = independentes or list(checagem)
        plani, alti = classificar_pec([math.hypot(checagem[n]['dE'], checagem[n]['dN']) for n in base],
                                      [checagem[n]['dH'] for n in base if checagem[n]['dH'] is not None])
        pdf.subtitulo('Classificação pelo PEC-PCD (ET-CQDG)')
        pdf.paragrafo('Classe atingida para cada escala (planimetria) e equidistância das curvas de nível (altimetria), '
                      'exigindo erro médio quadrático até o EP e 90%% dos pontos dentro do PEC. Calculado com %d ponto(s) %s.'
                      % (len(base), 'de checagem independentes' if independentes else
                         'que também foram usados como controle (o resultado tende a ser otimista; use pontos de checagem para uma avaliação independente)'), 8.5)
        pdf.tabela(['Escala'] + ['1:%s' % _fmt(s, 0) for s, _ in plani], [('Planimetria',) + tuple(c for _, c in plani)],
                   [30] + [29.6] * len(plani), ['L'] + ['C'] * len(plani))
        if alti:
            pdf.tabela(['Equidistância'] + ['%s m' % _fmt(e, 1) for e, _ in alti], [('Altimetria',) + tuple(c for _, c in alti)],
                       [30] + [37] * len(alti), ['L'] + ['C'] * len(alti))
        if len(base) < 20:
            pdf.paragrafo('Observação: a norma recomenda amostras maiores (tipicamente 20 pontos ou mais) para uma classificação formal.', 8, CINZA)
    else:
        pdf.paragrafo('A precisão ainda não foi conferida. No passo 6 da interface, clique no centro dos alvos no ortomosaico para medir os erros; '
                      'gere o relatório de novo para incluir a tabela e a classificação PEC-PCD.', 9, CINZA)

    # 5. processamento
    pdf.add_page()
    pdf.secao('5. Processamento')
    if tem_etapas:
        pdf.figura(fig('07_etapas.png'), 165)
    linhas = []
    for k, e in (st.get('etapas') or {}).items():
        linhas.append((ETAPAS_NOMES.get(k, k), time.strftime('%d/%m %H:%M:%S', time.localtime(e['inicio'])),
                       _dur((e.get('fim') or e['inicio']) - e['inicio'])))
    if linhas:
        pdf.tabela(['Etapa', 'Início', 'Duração'], linhas, [90, 50, 38], ['L', 'L', 'R'])
    if st.get('retomada_de'):
        pdf.paragrafo('Processamento retomado a partir da etapa "%s" (as etapas anteriores vêm de um processamento anterior).' % st['retomada_de'], 8.5)
    pdf.subtitulo('Parâmetros do ODM')
    pdf.set_font('DejaVu', '', 7.5)
    pdf.set_text_color(40, 50, 60)
    pdf.multi_cell(0, 4, ' '.join(st.get('args') or []) or '—', new_x='LMARGIN', new_y='NEXT')
    pdf.ln(2)
    if ctx.get('historico'):
        pdf.subtitulo('Histórico de processamentos')
        pdf.tabela(['Início', 'Resultado', 'Duração', 'Fotos'],
                   [(time.strftime('%d/%m/%Y %H:%M', time.localtime(h['inicio'])), h['estado'] + (' (retomado)' if h.get('retomada_de') else ''),
                     _dur((h.get('fim') or h['inicio']) - h['inicio']), str(h.get('fotos_usadas') or '—')) for h in ctx['historico'] if h.get('inicio')],
                   [50, 60, 40, 28], ['L', 'L', 'R', 'R'])
    pdf.subtitulo('Computador')
    pdf.paragrafo(ctx.get('computador', ''), 8.5)
    if ctx.get('relatorio_odm'):
        pdf.paragrafo('O relatório técnico do próprio ODM (estatísticas de alinhamento, resíduos de reprojeção, calibração da câmera) '
                      'está em: %s' % ctx['relatorio_odm'], 8.5, CINZA)

    caminho = os.path.join(pasta_saida, 'Relatorio_%s.pdf' % ctx['projeto'])
    pdf.output(caminho)
    return caminho


# ---------------------------------------------------------------- relatório de pontos de checagem

def _recorte(caminho_foto, x, y, destino, lado=240):
    """Recorte quadrado da foto em torno da marcação (com cruzeta), para conferência visual."""
    from PIL import Image, ImageDraw
    Image.MAX_IMAGE_PIXELS = None
    with Image.open(caminho_foto) as im:
        im = im.convert('RGB')
        x0 = int(min(max(x - lado, 0), max(im.width - 2 * lado, 0)))
        y0 = int(min(max(y - lado, 0), max(im.height - 2 * lado, 0)))
        rec = im.crop((x0, y0, x0 + 2 * lado, y0 + 2 * lado))
    d = ImageDraw.Draw(rec)
    cx, cy = x - x0, y - y0
    for cor, larg in (((255, 255, 255), 3), ((220, 30, 30), 1)):
        d.line([(cx - 28, cy), (cx - 8, cy)], fill=cor, width=larg)
        d.line([(cx + 8, cy), (cx + 28, cy)], fill=cor, width=larg)
        d.line([(cx, cy - 28), (cx, cy - 8)], fill=cor, width=larg)
        d.line([(cx, cy + 8), (cx, cy + 28)], fill=cor, width=larg)
    rec.thumbnail((520, 520))
    rec.save(destino, quality=88)
    return destino


def _cor_obs(tipo):
    return (40, 120, 60) if tipo == 'ok' else (170, 110, 0) if tipo == 'aviso' else (190, 40, 40)


def _marca_obs(tipo):
    return '✓ ' if tipo == 'ok' else '! ' if tipo == 'aviso' else '✗ '


def gerar_checagem(ctx, pasta_saida, logo):
    """Relatório de pontos de checagem (PDF), no padrão visual do relatório de processamento.
    ctx: montado por servidor.contexto_checagem (estado, precisao, voo, pasta_fotos, projeto)."""
    os.makedirs(pasta_saida, exist_ok=True)
    est = ctx['estado']
    prec = ctx.get('precisao') or {}
    a = prec.get('checagem')
    disc = prec.get('discrepancias') or {}
    v = ctx.get('voo') or {}
    pontos = {p['nome']: p for p in est['pontos']}
    controle = [p for p in est['pontos'] if p['papel'] == 'controle']
    nomes = list(a['pontos']) if a else []

    pdf = _PDF('Relatório de pontos de checagem · %s' % ctx['projeto'], logo)
    pdf.rodape = 'Drone Photogrammetry Studio · Relatório de pontos de checagem'
    pdf.alias_nb_pages()

    # capa
    pdf.add_page()
    pdf.set_fill_color(*MARINHO)
    pdf.rect(0, 0, 210, 297, 'F')
    pdf.set_fill_color(255, 255, 255)
    pdf.rect(0, 0, 210, 70, 'F')
    if logo:
        pdf.image(logo, 20, 22, h=24)
    for i, cor in enumerate((AZUL, CIANO, (108, 216, 182), VERDE)):
        pdf.set_fill_color(*cor)
        pdf.rect(i * 52.5, 70, 52.5, 3, 'F')
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(20, 110)
    pdf.set_font('DejaVu', 'B', 24)
    pdf.multi_cell(170, 11, 'Relatório de pontos\nde checagem', new_x='LMARGIN', new_y='NEXT')
    pdf.set_x(20)
    pdf.set_font('DejaVu', '', 14)
    pdf.set_text_color(*VERDE)
    pdf.cell(170, 10, ctx['projeto'], new_x='LMARGIN', new_y='NEXT')
    pdf.set_text_color(220, 232, 242)
    pdf.set_font('DejaVu', '', 10)
    pdf.set_xy(20, 240)
    for linha in ('Data do voo: %s, das %s às %s' % (v.get('data', '—'), v.get('hora_inicio', '—'), v.get('hora_fim', '—')),
                  'Câmera: %s · %s fotos' % (v.get('camera') or '—', v.get('total') or '—'),
                  'Pontos de checagem avaliados: %d' % (a['n'] if a else 0),
                  'Relatório gerado em %s' % time.strftime('%d/%m/%Y %H:%M')):
        pdf.set_x(20)
        pdf.cell(170, 6, linha, new_x='LMARGIN', new_y='NEXT')
    pdf.capa = False

    # 1. resumo e método
    pdf.add_page()
    pdf.secao('1. Resumo e método')
    if a:
        pdf.pares([('Pontos de checagem', '%d%s' % (a['n'], '' if a.get('conclusivo') else ' (amostra indicativa)')),
                   ('EMQ planimétrico', '%s cm' % _fmt(a['emq']['plani'] * 100, 1)),
                   ('EMQ altimétrico', '%s cm' % _fmt(a['emq']['H'] * 100, 1)),
                   ('CE90 / LE90', '%s / %s cm' % (_fmt(a['ce90'] * 100, 1), _fmt(a['le90'] * 100, 1))),
                   ('Deslocamento médio (E, N)', '%s, %s cm' % (_fmt(a['media']['E'] * 100, 1), _fmt(a['media']['N'] * 100, 1))),
                   ('Deslocamento médio (H)', '%s cm' % _fmt(a['media']['H'] * 100, 1))])
    else:
        pdf.paragrafo('Nenhum ponto de checagem com marcações suficientes (pelo menos 2 fotos) foi encontrado: não há o que avaliar.',
                      9, (198, 40, 40))
    pdf.subtitulo('Georreferenciamento do ajuste')
    if controle:
        pdf.paragrafo('O ajuste usou %d ponto(s) de controle. Os pontos de checagem não participaram do ajuste, o que os torna '
                      'independentes e permite avaliar a exatidão do produto.' % len(controle))
    else:
        pdf.paragrafo('O ajuste não usou pontos de controle: o modelo foi georreferenciado apenas pelas posições RTK das câmeras. '
                      'Os pontos de checagem são totalmente independentes e medem a exatidão do RTK do voo.')
    pdf.pares([('Câmera / resolução', '%s / %s' % (v.get('camera') or '—', v.get('resolucao') or '—')),
               ('Altura de voo / GSD', '%s m / %s cm/px' % (_fmt(v.get('altura'), 0), _fmt(v.get('gsd'), 1)))])
    for linha in ctx.get('notas') or []:
        pdf.paragrafo(linha, 8.5)
    pdf.paragrafo('Sistema de coordenadas dos pontos: EPSG:%s.' % est.get('epsg'), 8, CINZA)

    # 2. resultados
    pdf.secao('2. Resultados')
    if prec:
        _secao_precisao(pdf, {'discrepancias': disc, 'checagem': a, 'controle': None})
    else:
        pdf.paragrafo('A análise de precisão ainda não foi calculada (ou está desatualizada) para este projeto.', 9, CINZA)

    # 3. fichas por ponto
    if nomes:
        pdf.add_page()
        pdf.secao('3. Fichas dos pontos de checagem')
        for n in nomes:
            p, d = pontos[n], disc.get(n, {})
            if pdf.get_y() > 190:
                pdf.add_page()
            pdf.subtitulo('%s%s' % (n, '  (discrepância anômala)' if n in a['anomalos'] else ''))
            rms = '%s / %s' % (_fmt(p['prec_h'] * 100, 1) if p.get('prec_h') is not None else '—',
                               _fmt(p['prec_v'] * 100, 1) if p.get('prec_v') is not None else '—')
            pdf.tabela(['E (m)', 'N (m)', 'H elipsoidal (m)', 'RMS H / V (cm)', 'Solução'],
                       [(_fmt(p['E'], 3), _fmt(p['N'], 3), _fmt(p['H'], 3), rms, p.get('solucao') or '—')],
                       [34, 36, 40, 38, 30], ['R', 'R', 'R', 'R', 'L'])
            if d:
                pdf.paragrafo('Modelo menos campo: ΔE %s cm · ΔN %s cm · plani %s cm · ΔH %s cm. Triangulado em %s foto(s), '
                              'ângulo entre raios %s°.' % (
                                  _fmt(d['dE'] * 100, 1), _fmt(d['dN'] * 100, 1), _fmt(math.hypot(d['dE'], d['dN']) * 100, 1),
                                  _fmt(d['dH'] * 100, 1), d['fotos'], _fmt(d['angulo'], 0)), 8.5)
            marcas = est['marcas'].get(n, [])[:6]
            y0, lado = pdf.get_y(), 56
            n_img = 0
            for m in marcas:
                foto = os.path.join(ctx['pasta_fotos'], m['foto'])
                if not os.path.exists(foto):
                    continue
                col = n_img % 3
                if col == 0 and n_img:
                    y0 += lado + 7
                if col == 0 and y0 + lado + 7 > 278:
                    pdf.add_page()
                    y0 = pdf.get_y()
                rec = _recorte(foto, m['x'], m['y'], os.path.join(pasta_saida, 'rec_%s_%d.jpg' % (n, n_img)))
                pdf.image(rec, 16 + col * 61, y0, w=lado, h=lado)
                pdf.set_xy(16 + col * 61, y0 + lado)
                pdf.set_font('DejaVu', '', 6.5)
                pdf.set_text_color(*CINZA)
                pdf.cell(lado, 4, m['foto'][-26:] + (' · automática' if m.get('auto') else ''))
                n_img += 1
            pdf.set_y(y0 + (lado + 9 if n_img else 0))

    # 4. observações
    pdf.secao('4. Observações e limitações')
    for tipo, txt in (a['observacoes'] if a else []):
        pdf.paragrafo(_marca_obs(tipo) + txt, 8.5, _cor_obs(tipo))
    pdf.paragrafo('Este relatório avalia a exatidão posicional relativa ao referencial dos pontos de checagem. A exatidão absoluta '
                  'depende também da realização desse referencial (estação ou base usada na correção RTK).', 8, CINZA)
    caminho = os.path.join(pasta_saida, 'Relatorio_Checagem_%s.pdf' % ctx['projeto'])
    pdf.output(caminho)
    return caminho
