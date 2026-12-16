"""
Interface para o ODM nativo.

Servidor local (127.0.0.1) que conduz o processamento passo a passo:
projeto -> fotos -> pontos de controle -> parâmetros -> processamento -> resultados.

Roda com o Python do ODM (app\\venv), que já traz exifread, pyproj, PIL e rasterio.
Inicie pelo arquivo "Abrir Interface STUDIO.bat".
"""
import csv
import ctypes
import io
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import exifread
from PIL import Image, ImageOps
from pyproj import Transformer

AQUI = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(AQUI, 'web')
ODM_DIR = os.path.dirname(AQUI)
APP = os.path.join(ODM_DIR, 'app')
# rasterio/GDAL acham suas DLLs mesmo se o servidor for iniciado fora do win32env.bat do ODM
_BIN_ODM = os.path.join(APP, 'SuperBuild', 'install', 'bin')
if os.path.isdir(_BIN_ODM):
    os.add_dll_directory(_BIN_ODM)
    if _BIN_ODM.lower() not in os.environ.get('PATH', '').lower():
        os.environ['PATH'] = os.environ.get('PATH', '') + os.pathsep + _BIN_ODM
CONFIG = os.path.join(ODM_DIR, 'config.json')  # escrito pelo instalador (pasta dos projetos)


def _ler_config():
    try:
        with open(CONFIG, encoding='utf-8-sig') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


# Pasta dos projetos: a escolhida na instalação, ou "projetos" ao lado do programa (instalação manual).
PROJETOS = os.path.abspath(os.path.expandvars(_ler_config().get('pasta_projetos') or os.path.join(ODM_DIR, 'projetos')))
PORTA = int(os.environ.get('STUDIO_PORTA', '8765'))

EXT_FOTOS = ('.jpg', '.jpeg', '.tif', '.tiff', '.dng')


def e_foto(caminho):
    """Foto de verdade: extensão de imagem e não um arquivo '._' que o macOS cria em cartões de memória."""
    nome = os.path.basename(caminho)
    return nome.lower().endswith(EXT_FOTOS) and not nome.startswith('._')


def limpar_lixo_mac(projeto):
    """Tira da pasta de fotos os '._*' do macOS (o ODM tentaria lê-los como fotos)."""
    imgs = pasta(projeto, 'images')
    lixo = [f for f in os.listdir(imgs) if f.startswith('._')] if os.path.isdir(imgs) else []
    if lixo:
        os.makedirs(pasta(projeto, 'extras'), exist_ok=True)
        for f in lixo:
            os.replace(os.path.join(imgs, f), pasta(projeto, 'extras', f))
    return len(lixo)
NOME_VALIDO = re.compile(r'^[A-Za-z0-9_\-]{1,60}$')
SYSTEM32 = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32')

# Etapas do ODM na ordem em que rodam, com o % do progresso em que cada uma começa
# (valores de stages\odm_app.py) e o nome mostrado na interface.
ETAPAS = [
    ('dataset', 0, 'Carregando fotos'),
    ('split', 5, 'Dividindo o projeto'),
    ('merge', 5, 'Juntando partes'),
    ('opensfm', 5, 'Alinhando fotos (aerotriangulação)'),
    ('openmvs', 25, 'Gerando nuvem de pontos densa'),
    ('odm_filterpoints', 50, 'Filtrando nuvem de pontos'),
    ('odm_meshing', 52, 'Gerando malha 3D'),
    ('mvs_texturing', 60, 'Texturizando modelo 3D'),
    ('odm_georeferencing', 70, 'Georreferenciando'),
    ('odm_dem', 80, 'Gerando MDS/MDT'),
    ('odm_orthophoto', 90, 'Gerando ortomosaico'),
    ('odm_report', 98, 'Gerando relatório'),
    ('odm_postprocess', 99, 'Finalizando'),
    ('studio_pos', 99, 'Ajustes finais (resolução e nuvem do solo)'),
]

# Classificação do solo (filtro SMRF do PDAL). A janela (m) precisa ser maior que a maior
# edificação/objeto acima do terreno; a declividade e o limiar toleram terreno inclinado.
# Classificação do solo por tipo de terreno: SMRF (usado pelo ODM) e CSF (refaz o solo e o MDT no fim).
# CSF: tecido maior ignora edificações maiores; rigidez 3 = plano, 2 = ondulado, 1 = encostas.
# Teste em área urbana densa (412 fotos): o SMRF deixou as quadras no MDT com qualquer janela;
# o CSF com tecido de 2 m tirou praticamente todas, mantendo o relevo.
TERRENOS = {
    'aberto': {'nome': 'Área aberta / rural', 'scalar': 1.25, 'slope': 0.15, 'threshold': 0.5, 'window': 18,
               'csf': {'resolution': 1.0, 'rigidness': 3, 'threshold': 0.5}},
    'urbano': {'nome': 'Urbana (casas e quadras)', 'scalar': 1.25, 'slope': 0.15, 'threshold': 0.5, 'window': 35,
               'csf': {'resolution': 2.0, 'rigidness': 3, 'threshold': 0.5}},
    'urbano_denso': {'nome': 'Urbana densa / galpões', 'scalar': 1.25, 'slope': 0.12, 'threshold': 0.45, 'window': 60,
                     'csf': {'resolution': 3.0, 'rigidness': 3, 'threshold': 0.5}},
    'acidentado': {'nome': 'Terreno acidentado / encostas', 'scalar': 1.25, 'slope': 0.35, 'threshold': 0.7, 'window': 18,
                   'csf': {'resolution': 1.0, 'rigidness': 1, 'threshold': 0.5}},
    'vegetacao': {'nome': 'Vegetação densa', 'scalar': 1.25, 'slope': 0.2, 'threshold': 0.35, 'window': 25,
                  'csf': {'resolution': 1.0, 'rigidness': 2, 'threshold': 0.5}},
}
VALORES_BONITOS = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 75, 100]


def arredondar_cima(v):
    return next((b for b in VALORES_BONITOS if b >= v - 1e-9), round(v))


def resolucoes_sugeridas(gsd_cm):
    """Padrão a partir do GSD do voo: ortomosaico ≈ GSD, MDS ≈ 2×GSD, MDT ≈ 4×GSD."""
    g = gsd_cm or 5
    return {'res_orto': arredondar_cima(g), 'res_mds': arredondar_cima(2 * g), 'res_mdt': arredondar_cima(4 * g)}
ETAPA_POR_NOME = {e[0]: e for e in ETAPAS}

PERFIS = {
    'rapido': ['--fast-orthophoto', '--feature-quality', 'medium'],
    'padrao': ['--feature-quality', 'high', '--pc-quality', 'medium'],
    'alta': ['--feature-quality', 'ultra', '--pc-quality', 'high', '--mesh-size', '300000'],
}

# O que o ODM gera dentro da pasta do projeto ("limpar resultados" remove só isto).
SAIDAS_ODM = ('opensfm', 'openmvs', 'mve', 'submodels', 'entwine_pointcloud', '3d_tiles', 'cameras.json',
              'images.json', 'img_list.txt', 'benchmark.txt', 'log.json', 'options.json',
              'processamento.log', 'odm_saida.log', 'studio_preview.png')
FORA_DA_AREA = 'images_fora_da_area'  # fotos separadas temporariamente durante um processamento com ROI

PRODUTOS = [
    ('Ortomosaico', 'odm_orthophoto/odm_orthophoto.tif'),
    ('MDS (superfície)', 'odm_dem/dsm.tif'),
    ('MDT (terreno)', 'odm_dem/dtm.tif'),
    ('Nuvem de pontos classificada (LAZ)', 'odm_georeferencing/odm_georeferenced_model.laz'),
    ('Nuvem de pontos só do solo (LAZ)', 'odm_georeferencing/solo.laz'),
    ('Modelo 3D (OBJ)', 'odm_texturing/odm_textured_model_geo.obj'),
    ('Relatório de qualidade (PDF)', 'odm_report/report.pdf'),
    ('Pontos de controle usados', 'gcp_list.txt'),
    ('Relatório (PDF)', 'relatorio_studio'),
    ('True ortho (opcional)', 'true_ortho/true_ortho.tif'),
    ('True ortho: áreas de baixa confiança', 'true_ortho/baixa_confianca.gpkg'),
    ('True ortho híbrida: vegetação pelo ortomosaico ODM', 'true_ortho_hibrida/true_ortho.tif'),
    ('True ortho híbrida: áreas de baixa confiança', 'true_ortho_hibrida/baixa_confianca.gpkg'),
]

travas = {}
trabalhos = {}  # projeto -> dict com estado de importação/análise/processamento


def trava(projeto):
    return travas.setdefault(projeto, threading.Lock())


# Projetos guardados fora da pasta padrão (outro disco, unidade externa): nome -> pasta do projeto.
# O registro fica na pasta dos projetos, que o desinstalador mantém. A pasta do projeto sempre tem o
# mesmo nome do projeto (o ODM recebe a pasta-mãe e o nome).
EXTERNOS = os.path.join(PROJETOS, 'studio_projetos_externos.json')
_externos_cache = {'mtime': None, 'v': {}}
_trava_externos = threading.Lock()


def externos():
    try:
        mt = os.path.getmtime(EXTERNOS)
    except OSError:
        return {}
    if _externos_cache['mtime'] != mt:
        try:
            with open(EXTERNOS, encoding='utf-8') as f:
                v = json.load(f)
            _externos_cache.update(mtime=mt, v={k: v[k] for k in v if NOME_VALIDO.match(k)})
        except (OSError, ValueError):
            return _externos_cache['v']
    return _externos_cache['v']


def _registrar_externo(nome, caminho):
    """caminho=None tira o projeto do registro (volta a ser procurado na pasta padrão)."""
    with _trava_externos:
        reg = dict(externos())
        if caminho is None:
            reg.pop(nome, None)
        else:
            reg[nome] = os.path.abspath(caminho)
        os.makedirs(PROJETOS, exist_ok=True)
        tmp = EXTERNOS + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(reg, f, ensure_ascii=False, indent=1)
        os.replace(tmp, EXTERNOS)
        _externos_cache['mtime'] = None


def pasta(projeto, *partes):
    if not NOME_VALIDO.match(projeto or ''):
        raise ErroUsuario('Nome de projeto inválido. Use letras, números, "_" ou "-".')
    return os.path.join(externos().get(projeto) or os.path.join(PROJETOS, projeto), *partes)


def nomes_projetos():
    """Projetos da pasta padrão e os registrados em outros lugares."""
    locais = [n for n in (os.listdir(PROJETOS) if os.path.isdir(PROJETOS) else [])
              if NOME_VALIDO.match(n) and os.path.isdir(os.path.join(PROJETOS, n))]
    return sorted(set(locais) | set(externos()))


_verificacoes = {}   # caminho -> (momento, resposta, thread ainda esperando o disco)
PRAZO_UNIDADE_S = 3.0
VALIDADE_VERIFICACAO_S = 5.0


def pasta_acessivel(caminho):
    """os.path.isdir com prazo. Numa unidade de rede desconectada o Windows pode levar dezenas de segundos para
    responder, e a lista de projetos inteira ficaria parada esperando. Pastas locais respondem na hora; as
    demais têm PRAZO_UNIDADE_S para responder e, passado o prazo, valem como inacessíveis (a consulta
    continua em segundo plano e a resposta fica guardada por alguns segundos)."""
    agora = time.time()
    antes = _verificacoes.get(caminho)
    if antes and (agora - antes[0] < VALIDADE_VERIFICACAO_S or antes[2].is_alive()):
        return antes[1]
    resultado = {}

    def consultar():
        resultado['ok'] = os.path.isdir(caminho)

    t = threading.Thread(target=consultar, daemon=True)
    t.start()
    t.join(PRAZO_UNIDADE_S)
    ok = bool(resultado.get('ok')) if not t.is_alive() else False
    _verificacoes[caminho] = (agora, ok, t)
    return ok


def disponivel(projeto):
    caminho = pasta(projeto)
    if projeto not in externos():
        return os.path.isdir(caminho)      # pasta padrão: disco local
    return pasta_acessivel(caminho)


def nome_livre(nome):
    if os.path.exists(os.path.join(PROJETOS, nome)) or nome in externos():
        raise ErroUsuario('Já existe um projeto com esse nome.')


class ErroUsuario(Exception):
    pass


# ---------------------------------------------------------------- estado do projeto

def estado_padrao(projeto):
    return {
        'nome': projeto,
        'epsg': 31984,
        'pontos': [],
        'marcas': {},
        'vies': [0.0, 0.0],
        'parametros': {'perfil': 'padrao', 'dsm': True, 'dtm': True, 'usar_gcp': True,
                       'usar_roi': True, 'roi_filtrar_fotos': True, 'gpu_extracao': False,
                       # resolução em cm/pixel (None = sugerida pelo GSD do voo)
                       'res_orto': None, 'res_mds': None, 'res_mdt': None,
                       # classificação do solo para o MDT
                       'terreno': 'urbano', 'smrf': None, 'mdt_metodo': 'csf', 'pc_classify': True, 'solo_laz': True,
                       'usar_rtk': True, 'ondulacao_n': None, 'saida_sirgas': True,
                       'bordas': 'alta', 'modelo_3d': True, 'orto_malha_3d': False, 'so_ajuste': False},
        'checagem': {},
        'roi': None,  # lista de [lat, lon]
    }


def ler_estado(projeto):
    caminho = pasta(projeto, 'studio.json')
    estado = estado_padrao(projeto)
    if os.path.exists(caminho):
        with open(caminho, encoding='utf-8') as f:
            salvo = json.load(f)
        parametros = dict(estado['parametros'], **salvo.pop('parametros', {}))
        estado.update(salvo)
        estado['parametros'] = parametros
        estado['nome'] = projeto
    return estado


def salvar_estado(projeto, estado):
    caminho = pasta(projeto, 'studio.json')
    tmp = caminho + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(estado, f, ensure_ascii=False, indent=1)
    os.replace(tmp, caminho)


def trabalho(projeto):
    return trabalhos.setdefault(projeto, {})


# ---------------------------------------------------------------- projetos e importação

def listar_projetos():
    os.makedirs(PROJETOS, exist_ok=True)
    saida = []
    for nome in nomes_projetos():
        local = externos().get(nome)
        if not disponivel(nome):
            # registrado em outro lugar mas fora de alcance (unidade desconectada, letra mudou)
            saida.append({'nome': nome, 'local': local, 'indisponivel': True, 'fotos': 0, 'gb': 0, 'modificado': 0})
            continue
        mov = trabalho(nome).get('mover') or {}
        n = 0
        for sub in ('images', FORA_DA_AREA):
            d = pasta(nome, sub)
            if os.path.isdir(d):
                n += len([f for f in os.listdir(d) if e_foto(f)])
        st = status_execucao(nome)
        estado = ler_estado(nome)
        saida.append({
            'nome': nome,
            'fotos': n,
            'processado': os.path.exists(pasta(nome, 'odm_orthophoto', 'odm_orthophoto.tif')),
            'local': local,
            'movendo': mov if mov.get('rodando') else None,
            # resultado de uma mudança de lugar que terminou: mostrado uma vez na lista
            'mover_msg': (trabalho(nome).pop('mover', None) or {}).get('erro') or mov.get('aviso')
            if mov and not mov.get('rodando') and (mov.get('erro') or mov.get('aviso')) else None,
            'rodando': bool(st and st.get('estado') in ('preparando', 'rodando')),
            'ultimo': st.get('estado') if st else None,
            'roi': bool(estado.get('roi')),
            'pontos': len(estado.get('pontos', [])),
            'gb': round(_tamanho(pasta(nome)) / 2**30, 2),
            'modificado': os.path.getmtime(pasta(nome)),
        })
    return saida


def _sem_processamento(projeto):
    if not disponivel(projeto):
        raise ErroUsuario('A pasta do projeto não está acessível (%s). Conecte a unidade ou use "Localizar…".' % pasta(projeto))
    if (trabalho(projeto).get('mover') or {}).get('rodando'):
        raise ErroUsuario('O projeto está sendo movido. Aguarde terminar.')
    if rodando(projeto):
        raise ErroUsuario('O projeto está processando. Cancele ou aguarde terminar antes.')


def para_lixeira(caminhos):
    """Envia arquivos/pastas para a Lixeira do Windows (recuperáveis)."""
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [('hwnd', wintypes.HWND), ('wFunc', wintypes.UINT), ('pFrom', wintypes.LPCWSTR),
                    ('pTo', wintypes.LPCWSTR), ('fFlags', ctypes.c_uint16), ('fAnyOperationsAborted', wintypes.BOOL),
                    ('hNameMappings', ctypes.c_void_p), ('lpszProgressTitle', wintypes.LPCWSTR)]
    caminhos = [os.path.abspath(c) for c in caminhos if os.path.exists(c)]
    if not caminhos:
        return
    # FO_DELETE com FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    op = SHFILEOPSTRUCTW(None, 3, '\0'.join(caminhos) + '\0', None, 0x40 | 0x10 | 0x04 | 0x400, False, None, None)
    r = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if r != 0 or op.fAnyOperationsAborted:
        raise ErroUsuario('Não foi possível enviar para a Lixeira (código %d). Algum arquivo pode estar aberto em outro programa.' % r)


def renomear_projeto(projeto, novo):
    _sem_processamento(projeto)
    if not NOME_VALIDO.match(novo or ''):
        raise ErroUsuario('Nome inválido. Use só letras, números, "_" ou "-" (sem espaços nem acentos).')
    nome_livre(novo)
    externo = projeto in externos()
    destino = os.path.join(os.path.dirname(pasta(projeto)), novo)
    if os.path.exists(destino):
        raise ErroUsuario('Já existe uma pasta "%s" em %s.' % (novo, os.path.dirname(destino)))
    try:
        os.rename(pasta(projeto), destino)
    except OSError as e:
        raise ErroUsuario('Não foi possível renomear (algum arquivo do projeto está aberto?): %s' % e)
    if externo:
        _registrar_externo(novo, destino)
        _registrar_externo(projeto, None)
    trabalhos.pop(projeto, None)
    with trava(novo):
        estado = ler_estado(novo)
        salvar_estado(novo, estado)
    return {'nome': novo}


def _tipo_unidade(caminho):
    """3 = disco fixo (tem Lixeira); 2 = removível e 4 = rede (sem Lixeira: apagar seria definitivo)."""
    caminho = os.path.abspath(caminho)
    if caminho.startswith('\\\\'):
        return 4
    return ctypes.windll.kernel32.GetDriveTypeW(os.path.splitdrive(caminho)[0] + '\\')


def excluir_projeto(projeto):
    externo = projeto in externos()
    if externo and not disponivel(projeto):
        _registrar_externo(projeto, None)  # pasta inacessível: só sai da lista
        trabalhos.pop(projeto, None)
        return {'ok': True, 'aviso': 'O projeto saiu da lista. A pasta não foi apagada (estava inacessível).'}
    _sem_processamento(projeto)
    if externo and _tipo_unidade(pasta(projeto)) != 3:
        _registrar_externo(projeto, None)
        trabalhos.pop(projeto, None)
        return {'ok': True, 'aviso': 'O projeto saiu da lista, mas a pasta continua em %s: essa unidade (removível ou de rede) '
                                     'não tem Lixeira, e o programa não apaga nada de forma definitiva. Apague-a manualmente se quiser.'
                                     % pasta(projeto)}
    para_lixeira([pasta(projeto)])
    if externo:
        _registrar_externo(projeto, None)
    trabalhos.pop(projeto, None)
    return {'ok': True}


def limpar_resultados(projeto):
    _sem_processamento(projeto)
    base = pasta(projeto)
    alvos = [os.path.join(base, n) for n in os.listdir(base)
             if n in SAIDAS_ODM or n.startswith('odm_') or n in ('studio_status.json', 'studio_execucao.json')]
    para_lixeira(alvos)
    with trava(projeto):
        estado = ler_estado(projeto)
        estado['checagem'] = {}
        salvar_estado(projeto, estado)
    return {'removidos': len(alvos)}


# ---------------------------------------------------------------- mover projeto para outro lugar

def _validar_destino_pasta(caminho):
    if ' ' in caminho:
        raise ErroUsuario('O caminho tem espaços (%s). O ODM falha com espaços no caminho: escolha ou crie uma pasta sem espaços.' % caminho)


def _corrigir_caminhos(base, antigo, novo):
    """Troca o caminho antigo pelo novo nos arquivos de texto pequenos do projeto (o ODM grava alguns
    caminhos absolutos, ex.: img_list.txt e opensfm/image_list.txt). Retomar um processamento depois de
    mover depende disso; um processamento novo regrava tudo."""
    variantes = set()
    for a, n in ((antigo, novo), (antigo.replace('\\', '/'), novo.replace('\\', '/')),
                 (json.dumps(antigo)[1:-1], json.dumps(novo)[1:-1])):
        variantes.add((a.encode('utf-8'), n.encode('utf-8')))
    trocados = 0
    for pasta_ in (base, os.path.join(base, 'opensfm'), os.path.join(base, 'odm_georeferencing')):
        if not os.path.isdir(pasta_):
            continue
        for nome in os.listdir(pasta_):
            arq = os.path.join(pasta_, nome)
            if not os.path.isfile(arq) or not nome.lower().endswith(('.txt', '.json', '.yaml', '.yml')) or os.path.getsize(arq) > 20 * 2**20:
                continue
            with open(arq, 'rb') as f:
                dados = f.read()
            novo_ = dados
            for a, n in variantes:
                novo_ = novo_.replace(a, n)
            if novo_ != dados:
                with open(arq, 'wb') as f:
                    f.write(novo_)
                trocados += 1
    return trocados


def _arquivos(base):
    for raiz, _, nomes in os.walk(base):
        for n in nomes:
            c = os.path.join(raiz, n)
            yield c, os.path.relpath(c, base)


def mover_projeto(projeto, destino_pasta):
    """Move a pasta do projeto para destino_pasta\\<projeto> e guarda a referência. No mesmo disco é
    instantâneo (renomeia); entre discos copia em segundo plano, confere arquivo por arquivo e só então
    apaga a pasta antiga. Para voltar à pasta padrão, escolha a pasta dos projetos como destino."""
    _sem_processamento(projeto)
    destino_pasta = os.path.abspath(os.path.expandvars(destino_pasta or ''))
    if not os.path.isdir(destino_pasta):
        raise ErroUsuario('A pasta de destino não existe: %s' % destino_pasta)
    origem = os.path.abspath(pasta(projeto))
    final = os.path.join(destino_pasta, projeto)
    _validar_destino_pasta(final)
    if os.path.normcase(final) == os.path.normcase(origem):
        raise ErroUsuario('O projeto já está nessa pasta.')
    if os.path.normcase(final).startswith(os.path.normcase(origem) + os.sep):
        raise ErroUsuario('O destino não pode ficar dentro da própria pasta do projeto.')
    if os.path.exists(final):
        raise ErroUsuario('Já existe uma pasta "%s" em %s.' % (projeto, destino_pasta))
    volta_padrao = os.path.normcase(destino_pasta) == os.path.normcase(PROJETOS)

    def registrar():
        _registrar_externo(projeto, None if volta_padrao else final)
        _corrigir_caminhos(final, origem, final)
        trabalhos.pop(projeto, None)

    if os.path.splitdrive(origem)[0].lower() == os.path.splitdrive(final)[0].lower() and not origem.startswith('\\\\'):
        try:
            os.rename(origem, final)
        except OSError as e:
            raise ErroUsuario('Não foi possível mover (algum arquivo do projeto está aberto em outro programa?): %s' % e)
        registrar()
        return {'movido': True, 'destino': final}

    total = _tamanho(origem)
    livre = shutil.disk_usage(destino_pasta).free
    if total > livre * 0.98:
        raise ErroUsuario('Espaço insuficiente no destino: o projeto ocupa %.1f GB e há %.1f GB livres.' % (total / 2**30, livre / 2**30))
    estado = {'rodando': True, 'copiado': 0, 'total': total, 'destino': final, 'erro': None, 'fase': 'copiando'}
    trabalho(projeto)['mover'] = estado

    def rodar():
        try:
            for arq, rel in _arquivos(origem):
                dst = os.path.join(final, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(arq, dst)
                estado['copiado'] += os.path.getsize(arq)
            estado['fase'] = 'conferindo'
            faltando = [rel for arq, rel in _arquivos(origem)
                        if not os.path.isfile(os.path.join(final, rel)) or os.path.getsize(os.path.join(final, rel)) != os.path.getsize(arq)]
            if faltando:
                raise RuntimeError('%d arquivo(s) não conferem na cópia (ex.: %s)' % (len(faltando), faltando[0]))
            # a cópia conferiu: a referência passa para o destino antes de apagar a origem
            _registrar_externo(projeto, None if volta_padrao else final)
            _corrigir_caminhos(final, origem, final)
            estado['fase'] = 'removendo a pasta antiga'
            shutil.rmtree(origem, ignore_errors=True)
            if os.path.exists(origem):
                estado['aviso'] = 'A cópia ficou pronta, mas parte da pasta antiga não pôde ser apagada (arquivo aberto?): %s' % origem
            estado['fase'] = 'concluído'
        except Exception as e:  # noqa: BLE001 - a origem continua intacta e referenciada
            estado['erro'] = 'Não foi possível mover: %s. O projeto continua em %s.' % (e, origem)
            if externos().get(projeto) != origem and not os.path.isdir(pasta(projeto)):
                _registrar_externo(projeto, origem if os.path.normcase(os.path.dirname(origem)) != os.path.normcase(PROJETOS) else None)
            shutil.rmtree(final, ignore_errors=True)  # só a cópia incompleta, que este processo criou
        finally:
            estado['rodando'] = False

    threading.Thread(target=rodar, daemon=True).start()
    return {'movido': False, 'em_andamento': True, 'destino': final, 'total_gb': total / 2**30}


def localizar_projeto(projeto, caminho):
    """Aponta um projeto registrado para a pasta onde ele está agora (ex.: a letra da unidade mudou)."""
    caminho = os.path.abspath(caminho or '')
    if not os.path.isfile(os.path.join(caminho, 'studio.json')):
        raise ErroUsuario('Essa pasta não parece ser um projeto (não tem o arquivo studio.json).')
    if os.path.basename(caminho) != projeto:
        raise ErroUsuario('A pasta precisa ter o nome do projeto ("%s"); a escolhida se chama "%s".' % (projeto, os.path.basename(caminho)))
    _validar_destino_pasta(caminho)
    antigo = externos().get(projeto)
    if os.path.normcase(os.path.dirname(caminho)) == os.path.normcase(PROJETOS):
        _registrar_externo(projeto, None)
    else:
        _registrar_externo(projeto, caminho)
    if antigo:
        _corrigir_caminhos(caminho, antigo, caminho)
    trabalhos.pop(projeto, None)
    return {'nome': projeto, 'local': caminho}


def vincular_projeto(caminho):
    """Abre um projeto que está em outra pasta (ex.: cópia recebida de um colega) sem copiá-lo."""
    caminho = os.path.abspath(caminho or '')
    nome = os.path.basename(caminho)
    if not os.path.isfile(os.path.join(caminho, 'studio.json')) and not os.path.isdir(os.path.join(caminho, 'images')):
        raise ErroUsuario('Essa pasta não parece ser um projeto (precisa do arquivo studio.json ou da pasta images).')
    if not NOME_VALIDO.match(nome):
        raise ErroUsuario('O nome da pasta ("%s") precisa ter só letras, números, "_" ou "-": renomeie a pasta e tente de novo.' % nome)
    _validar_destino_pasta(caminho)
    if os.path.normcase(os.path.dirname(caminho)) == os.path.normcase(PROJETOS):
        return {'nome': nome}  # já está na pasta padrão
    nome_livre(nome)
    _registrar_externo(nome, caminho)
    return {'nome': nome, 'local': caminho}


def _ligar_ou_copiar(src, dst):
    try:
        os.link(src, dst)  # mesma unidade: não ocupa espaço extra
    except OSError:
        shutil.copy2(src, dst)


def duplicar_projeto(projeto, novo):
    if not NOME_VALIDO.match(novo or ''):
        raise ErroUsuario('Nome inválido. Use só letras, números, "_" ou "-" (sem espaços nem acentos).')
    nome_livre(novo)
    os.makedirs(pasta(novo, 'images'))
    for sub in ('images', FORA_DA_AREA):
        d = pasta(projeto, sub)
        if os.path.isdir(d):
            for f in os.listdir(d):
                if e_foto(f):
                    _ligar_ou_copiar(os.path.join(d, f), pasta(novo, 'images', f))
    if os.path.isdir(pasta(projeto, 'extras')):
        shutil.copytree(pasta(projeto, 'extras'), pasta(novo, 'extras'))
    if os.path.exists(pasta(projeto, 'studio_fotos.json')):
        shutil.copy2(pasta(projeto, 'studio_fotos.json'), pasta(novo, 'studio_fotos.json'))
    estado = ler_estado(projeto)
    estado['checagem'] = {}
    estado['nome'] = novo
    salvar_estado(novo, estado)
    return {'nome': novo}


def adicionar_fotos(projeto, origem, arquivos=None):
    _sem_processamento(projeto)
    existentes = set(os.listdir(pasta(projeto, 'images')))
    if arquivos:
        candidatas = {os.path.basename(a): a for a in arquivos if e_foto(a) and os.path.isfile(a)}
    else:
        origem = (origem or '').strip().strip('"')
        if not os.path.isdir(origem):
            raise ErroUsuario('Pasta não encontrada: %s' % origem)
        candidatas = {f: os.path.join(origem, f) for f in os.listdir(origem) if e_foto(f)}
    novas = sorted(f for f in candidatas if f not in existentes)
    if not novas:
        raise ErroUsuario('Nenhuma foto nova (fotos com o mesmo nome das que já estão no projeto são ignoradas).')
    for f in novas:
        _ligar_ou_copiar(candidatas[f], pasta(projeto, 'images', f))
    cache = pasta(projeto, 'studio_fotos.json')
    if os.path.exists(cache):
        os.remove(cache)  # força reler GPS/câmera de todas as fotos
    return {'adicionadas': len(novas)}


def escolher_no_windows(tipo, inicial=''):
    """Abre a janela padrão do Windows para escolher pasta/fotos/arquivo (a interface roda nesta máquina)."""
    filtros = {
        'fotos': 'Fotos do drone (*.jpg;*.jpeg;*.tif;*.tiff;*.dng)|*.jpg;*.jpeg;*.tif;*.tiff;*.dng|Todos os arquivos (*.*)|*.*',
        'gcp': ('Arquivos de pontos|*.txt;*.csv;*.tsv;*.xlsx;*.ods;*.kml;*.kmz;*.geojson;*.json;*.gpx;*.shp;*.gpkg;*.dxf;*.gml'
                '|Todos os arquivos (*.*)|*.*'),
    }
    inicial = inicial if inicial and os.path.isdir(inicial) else ''
    titulos = {'pasta': 'Escolha a pasta com as fotos do voo',
               'destino': 'Escolha onde guardar o projeto (será criada uma pasta com o nome do projeto)',
               'projeto': 'Escolha a pasta do projeto (a que tem o arquivo studio.json)'}
    if tipo in titulos:
        corpo = ("$d = New-Object System.Windows.Forms.FolderBrowserDialog; $d.Description = '%s';"
                 "$d.ShowNewFolderButton = $%s; if ('%s') { $d.SelectedPath = '%s' };"
                 "if ($d.ShowDialog($dono) -eq 'OK') { @($d.SelectedPath) }") % (
            titulos[tipo], 'true' if tipo == 'destino' else 'false', inicial.replace("'", "''"), inicial.replace("'", "''"))
    else:
        corpo = ("$d = New-Object System.Windows.Forms.OpenFileDialog; $d.Filter = '%s'; $d.Multiselect = $%s;"
                 "$d.Title = '%s'; if ('%s') { $d.InitialDirectory = '%s' };"
                 "if ($d.ShowDialog($dono) -eq 'OK') { $d.FileNames }") % (
            filtros[tipo], 'true' if tipo == 'fotos' else 'false',
            'Escolha as fotos do voo (Ctrl+A seleciona todas)' if tipo == 'fotos' else 'Escolha o arquivo de pontos de controle',
            inicial.replace("'", "''"), inicial.replace("'", "''"))
    script = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; Add-Type -AssemblyName System.Windows.Forms;"
              "$dono = New-Object System.Windows.Forms.Form -Property @{TopMost=$true; ShowInTaskbar=$false; Width=1; Height=1; StartPosition='CenterScreen'};"
              "$dono.Show(); $dono.Activate(); $r = & { %s }; $dono.Close(); ConvertTo-Json -Compress @($r)") % corpo
    ps = os.path.join(SYSTEM32, 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    r = subprocess.run([ps, '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-Command', script],
                       capture_output=True, timeout=600, creationflags=0x08000000)
    saida = r.stdout.decode('utf-8', 'replace').strip()
    caminhos = [c for c in (json.loads(saida) if saida else []) if c] if saida.startswith('[') else ([saida] if saida else [])
    resposta = {'caminhos': caminhos}
    if tipo == 'pasta' and caminhos:
        resposta['fotos'] = len([f for f in os.listdir(caminhos[0]) if e_foto(f)])
    return resposta


def criar_projeto(nome, origem, arquivos=None, local=None):
    """local: pasta onde criar o projeto (vazio = pasta padrão dos projetos). Fora da pasta padrão o
    projeto fica registrado em studio_projetos_externos.json, como um projeto movido."""
    if not NOME_VALIDO.match(nome or ''):
        raise ErroUsuario('Nome inválido. Use só letras, números, "_" ou "-" (sem espaços nem acentos).')
    nome_livre(nome)
    local = os.path.abspath(os.path.expandvars(local.strip().strip('"'))) if (local or '').strip() else PROJETOS
    externo = os.path.normcase(local) != os.path.normcase(PROJETOS)
    if externo and not os.path.isdir(local):
        raise ErroUsuario('A pasta escolhida para o projeto não existe: %s' % local)
    destino = os.path.join(local, nome)
    _validar_destino_pasta(destino)
    if os.path.exists(destino):
        raise ErroUsuario('Já existe uma pasta "%s" em %s.' % (nome, local))
    if arquivos:
        arquivos = [a for a in arquivos if e_foto(a) and os.path.isfile(a)]
        if len(arquivos) < 5:
            raise ErroUsuario('Foram escolhidas só %d fotos. São necessárias pelo menos 5.' % len(arquivos))
        if len({os.path.basename(a).lower() for a in arquivos}) != len(arquivos):
            raise ErroUsuario('Há fotos com o mesmo nome em pastas diferentes. Renomeie ou escolha uma pasta só.')
        origem = os.path.dirname(arquivos[0])
        fotos = [os.path.basename(a) for a in sorted(arquivos)]
        caminhos_fotos = {os.path.basename(a): a for a in arquivos}
    else:
        origem = (origem or '').strip().strip('"')
        if not os.path.isdir(origem):
            raise ErroUsuario('Pasta das fotos não encontrada: %s' % origem)
        fotos = [f for f in sorted(os.listdir(origem)) if e_foto(f)]
        caminhos_fotos = {f: os.path.join(origem, f) for f in fotos}
        if len(fotos) < 5:
            raise ErroUsuario('A pasta tem só %d fotos. São necessárias pelo menos 5.' % len(fotos))
    os.makedirs(local, exist_ok=True)
    if os.path.splitdrive(origem)[0].lower() != os.path.splitdrive(destino)[0].lower():
        # fotos copiadas (outro disco): precisam caber, com folga para o processamento
        tam = sum(os.path.getsize(c) for c in caminhos_fotos.values())
        livre = shutil.disk_usage(local).free
        if tam > livre * 0.9:
            raise ErroUsuario('Espaço insuficiente em %s: as fotos ocupam %.1f GB e há %.1f GB livres.' % (local, tam / 2**30, livre / 2**30))
    if externo:
        _registrar_externo(nome, destino)
    try:
        os.makedirs(os.path.join(destino, 'images'))
    except OSError as e:
        if externo:
            _registrar_externo(nome, None)
        raise ErroUsuario('Não foi possível criar a pasta do projeto em %s: %s' % (local, e))
    os.makedirs(os.path.join(destino, 'extras'))
    salvar_estado(nome, estado_padrao(nome))
    t = trabalho(nome)
    t['importacao'] = {'total': len(fotos), 'feito': 0, 'erro': None}

    def copiar():
        mesmo_disco = os.path.splitdrive(origem)[0].lower() == os.path.splitdrive(destino)[0].lower()
        try:
            for f in fotos:
                src, dst = caminhos_fotos[f], os.path.join(destino, 'images', f)
                try:
                    if mesmo_disco:
                        os.link(src, dst)  # não ocupa espaço extra
                    else:
                        shutil.copy2(src, dst)
                except OSError:
                    shutil.copy2(src, dst)
                t['importacao']['feito'] += 1
            for f in os.listdir(origem):
                if f.lower().endswith(('.mrk', '.obs', '.nav', '.bin')):
                    shutil.copy2(os.path.join(origem, f), os.path.join(destino, 'extras', f))
        except Exception as e:  # noqa: BLE001 - mostrado na interface
            t['importacao']['erro'] = str(e)

    threading.Thread(target=copiar, daemon=True).start()
    return {'nome': nome, 'fotos': len(fotos)}


# ---------------------------------------------------------------- análise das fotos (EXIF)

def _racional(v):
    return float(v.num) / float(v.den) if v.den else 0.0


def _graus(tag, ref):
    d, m, s = [_racional(x) for x in tag.values]
    g = d + m / 60 + s / 3600
    return -g if str(ref) in ('S', 'W') else g


def _xmp(texto, chave):
    m = re.search(chave + r'="([-+\d.]+)"', texto) or re.search('<[^>]*' + chave + r'>([-+\d.]+)<', texto)
    return float(m.group(1)) if m else None


def _xmp_texto(texto, chave):
    m = re.search(chave + r'="([^"]*)"', texto) or re.search('<[^>]*' + chave + r'>([^<]*)<', texto)
    return m.group(1).strip() if m else None


# RtkFlag da DJI: 50 = fixo, 34 = flutuante, 16 = solução simples (sem correção), 0 = sem posição
RTK_FLAGS = {50: 'fixo', 34: 'flutuante', 16: 'simples', 0: 'sem solução'}


def ler_foto(caminho):
    with open(caminho, 'rb') as fh:
        tags = exifread.process_file(fh, details=False)
        fh.seek(0)
        xmp = fh.read(262144).decode('latin1', 'ignore')
    if 'GPS GPSLatitude' not in tags:
        return None
    larg = int(str(tags.get('EXIF ExifImageWidth', 0)) or 0)
    alt = int(str(tags.get('EXIF ExifImageLength', 0)) or 0)
    if not larg or not alt:
        with Image.open(caminho) as im:
            larg, alt = im.size
    f35 = tags.get('EXIF FocalLengthIn35mmFilm')
    f35 = float(str(f35)) if f35 and str(f35) not in ('0', '') else None
    focal = tags.get('EXIF FocalLength')
    # distância focal em pixels a partir da equivalente 35 mm (diagonal de 43,27 mm)
    fpx = f35 * math.hypot(larg, alt) / 43.27 if f35 else 0.83 * max(larg, alt)
    gps_alt = tags.get('GPS GPSAltitude')
    yaw = _xmp(xmp, 'GimbalYawDegree')
    if yaw is None:
        yaw = _xmp(xmp, 'FlightYawDegree') or 0.0
    return {
        'lat': _graus(tags['GPS GPSLatitude'], tags.get('GPS GPSLatitudeRef', 'N')),
        'lon': _graus(tags['GPS GPSLongitude'], tags.get('GPS GPSLongitudeRef', 'E')),
        'alt': _racional(gps_alt.values[0]) if gps_alt else None,
        'rel': _xmp(xmp, 'RelativeAltitude'),
        'yaw': yaw,
        'pitch': _xmp(xmp, 'GimbalPitchDegree'),
        'w': larg, 'h': alt, 'fpx': fpx,
        'focal': _racional(focal.values[0]) if focal else None,
        'camera': str(tags.get('Image Model', '')).strip(),
        'data': str(tags.get('EXIF DateTimeOriginal', '')),
        # altitude que o ODM usa nas DJI (XMP) e dados do RTK, quando houver
        'alt_xmp': _xmp(xmp, 'AbsoluteAltitude'),
        'alt_tipo': _xmp_texto(xmp, 'AltitudeType'),
        'rtk_flag': _xmp(xmp, 'RtkFlag'),
        'rtk_std_h': max([v for v in (_xmp(xmp, 'RtkStdLon'), _xmp(xmp, 'RtkStdLat')) if v is not None], default=None),
        'rtk_std_v': _xmp(xmp, 'RtkStdHgt'),
    }


def analisar_fotos(projeto):
    t = trabalho(projeto)
    if t.get('analise', {}).get('rodando'):
        return
    imgs = pasta(projeto, 'images')
    nomes = sorted(f for f in os.listdir(imgs) if e_foto(f))
    t['analise'] = {'rodando': True, 'total': len(nomes), 'feito': 0, 'erro': None}

    def rodar():
        fotos = {}
        try:
            for n in nomes:
                info = ler_foto(os.path.join(imgs, n))
                if info:
                    fotos[n] = info
                t['analise']['feito'] += 1
            with open(pasta(projeto, 'studio_fotos.json'), 'w', encoding='utf-8') as f:
                json.dump(fotos, f)
        except Exception as e:  # noqa: BLE001
            t['analise']['erro'] = str(e)
        t['analise']['rodando'] = False

    threading.Thread(target=rodar, daemon=True).start()


def ler_fotos(projeto):
    caminho = pasta(projeto, 'studio_fotos.json')
    if not os.path.exists(caminho):
        return None
    with open(caminho, encoding='utf-8') as f:
        return json.load(f)


def resumo_rtk(vals):
    """Situação do RTK das fotos (DJI): quantas com solução fixa e a precisão informada pelo receptor."""
    com = [v for v in vals if v.get('rtk_flag') is not None]
    if not com:
        return None
    cont = {}
    for v in com:
        nome = RTK_FLAGS.get(int(v['rtk_flag']), 'código %d' % int(v['rtk_flag']))
        cont[nome] = cont.get(nome, 0) + 1
    fixas = [v for v in com if int(v['rtk_flag']) == 50]
    med = lambda k: statistics.median([v[k] for v in fixas if v.get(k) is not None]) if any(v.get(k) is not None for v in fixas) else None  # noqa: E731
    tipos = sorted({v.get('alt_tipo') for v in com if v.get('alt_tipo')})
    return {'fotos': len(com), 'situacao': cont, 'fixas': len(fixas), 'pct_fixas': 100.0 * len(fixas) / len(vals),
            'std_h_mediana': med('rtk_std_h'), 'std_v_mediana': med('rtk_std_v'), 'tipos_altitude': tipos,
            'usar': len(fixas) >= 0.9 * len(vals)}


def resumo_fotos(projeto):
    fotos = ler_fotos(projeto)
    imgs = pasta(projeto, 'images')
    total = len([f for f in os.listdir(imgs) if e_foto(f)]) if os.path.isdir(imgs) else 0
    if fotos is None:
        return {'analisado': False, 'total': total}
    vals = list(fotos.values())
    rel = [v['rel'] for v in vals if v.get('rel') is not None]
    pitch = [v['pitch'] for v in vals if v.get('pitch') is not None]
    datas = sorted(v['data'] for v in vals if v.get('data'))
    altura = statistics.median(rel) if rel else None
    gsd = None
    if altura and vals and vals[0].get('fpx'):
        gsd = altura / vals[0]['fpx'] * 100  # cm/pixel
    return {
        'analisado': True,
        'total': total,
        'com_gps': len(vals),
        'camera': vals[0]['camera'] if vals else '',
        'resolucao': '%d x %d' % (vals[0]['w'], vals[0]['h']) if vals else '',
        'altura_mediana': altura,
        'altura_min': min(rel) if rel else None,
        'altura_max': max(rel) if rel else None,
        'gsd_cm': gsd,
        'obliquas': sum(1 for p in pitch if p > -80),
        'rtk': resumo_rtk(vals),
        'inicio': datas[0] if datas else '',
        'fim': datas[-1] if datas else '',
        'centros': [[round(v['lat'], 7), round(v['lon'], 7), n] for n, v in sorted(fotos.items())],
    }


# ---------------------------------------------------------------- pontos de controle: leitura de arquivos
#
# Formatos aceitos:
#   .txt / .csv / .tsv  com ou sem cabeçalho, separador ; , tab | ou espaços, vírgula ou ponto decimal,
#                       coordenadas UTM (E/N em qualquer ordem) ou geográficas (graus decimais ou G°M'S")
#   .xlsx / .ods        primeira planilha, mesmas regras de colunas
#   .shp .gpkg .dxf .gml  feições de ponto (sistema lido do próprio arquivo)
#   .kml / .kmz         marcadores (Placemark) com ponto
#   .geojson / .json    feições do tipo Point
#   .gpx                waypoints
#   gcp_list.txt        arquivo de GCP do ODM/WebODM (importa também as marcações nas fotos)

COLS = {
    'nome': ['label', 'nome', 'name', 'ponto', 'id', 'point', 'pt', 'marco', 'vertice', 'vértice'],
    'codigo': ['codigo', 'código', 'code', 'cod', 'descricao', 'descrição', 'desc'],
    'E': ['easting', 'leste', 'este', 'e', 'x', 'coord_e', 'utm_e', 'e (m)', 'x (m)'],
    'N': ['northing', 'norte', 'n', 'y', 'coord_n', 'utm_n', 'n (m)', 'y (m)'],
    'lat': ['lat', 'latitude', 'lat_dd', 'latitude (graus)'],
    'lon': ['lon', 'long', 'longitude', 'lng', 'lon_dd', 'longitude (graus)'],
    'H': ['altura geoidal', 'altitude ortometrica', 'altitude ortométrica', 'ortometrica', 'ortométrica', 'altitude',
          'altura', 'cota', 'elevacao', 'elevação', 'elev', 'ele', 'h', 'z', 'alt', 'h (m)', 'z (m)', 'altitude geométrica',
          'altura elipsoidal'],
    'prec_e': ['accuracy_e', 'rms da longitude', 'sigma_e', 'desvio_e', 'sigma e', 'precisao_e', 'precisão e'],
    'prec_n': ['accuracy_n', 'rms da latitude', 'sigma_n', 'desvio_n', 'sigma n', 'precisao_n', 'precisão n'],
    'prec_v': ['accuracy_u', 'vrms', 'sigma_h', 'sigma_u', 'desvio_h', 'sigma h', 'precisao_h', 'precisão h'],
    'solucao': ['solução', 'solucao', 'solution', 'fix', 'status', 'tipo de solução'],
}


def _achar_coluna(cabecalho, chave):
    normal = [c.strip().lower() for c in cabecalho]
    for alvo in COLS[chave]:
        if alvo in normal:
            return normal.index(alvo)
    return None


def _texto(bruto):
    try:
        return bruto.decode('utf-8-sig')
    except UnicodeDecodeError:
        return bruto.decode('cp1252', errors='replace')  # arquivos exportados por softwares GNSS no Windows


def _num(v):
    """Número em qualquer notação: 1234.56, 1234,56, 1.234,56, 1,234.56 ou G°M'S" com hemisfério."""
    s = str(v).strip().replace(' ', '').replace(' ', '')
    if not s:
        raise ValueError('vazio')
    m = re.match(r'^([-+]?)(\d+)[°ºd:](\d+)[\'′m:]([\d.,]+)["″s]?([NSEWLOnseiwlo]?)$', s)
    if m:
        g = int(m.group(2)) + int(m.group(3)) / 60 + float(m.group(4).replace(',', '.')) / 3600
        return -g if m.group(1) == '-' or m.group(5).upper() in ('S', 'W', 'O') else g
    if ',' in s and '.' in s:
        s = s.replace('.', '').replace(',', '.') if s.rfind(',') > s.rfind('.') else s.replace(',', '')
    elif ',' in s:
        s = s.replace(',', '.')
    return float(s)


def _e_num(v):
    try:
        _num(v)
        return True
    except (ValueError, TypeError):
        return False


def _tabela_de_linhas(linhas):
    amostra = linhas[:8]
    for d in (';', '\t', '|', ','):
        contagens = {l.count(d) for l in amostra}
        if len(contagens) == 1 and contagens.pop() >= 2:
            return [[c.strip() for c in r] for r in csv.reader(linhas, delimiter=d)]
    return [l.split() for l in linhas]


def _tabela_xlsx(bruto):
    import zipfile
    import xml.etree.ElementTree as ET
    ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with zipfile.ZipFile(io.BytesIO(bruto)) as z:
        compartilhadas = []
        if 'xl/sharedStrings.xml' in z.namelist():
            for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si', ns):
                compartilhadas.append(''.join(t.text or '' for t in si.iter('{%s}t' % ns['m'])))
        planilhas = sorted(n for n in z.namelist() if re.match(r'xl/worksheets/sheet\d+\.xml$', n))
        raiz = ET.fromstring(z.read(planilhas[0]))
    tabela = []
    for row in raiz.iter('{%s}row' % ns['m']):
        linha = {}
        for c in row.findall('m:c', ns):
            col = re.match(r'[A-Z]+', c.get('r')).group(0)
            idx = 0
            for ch in col:
                idx = idx * 26 + ord(ch) - 64
            v = c.find('m:v', ns)
            if c.get('t') == 's' and v is not None:
                texto = compartilhadas[int(v.text)]
            elif c.get('t') == 'inlineStr':
                texto = ''.join(t.text or '' for t in c.iter('{%s}t' % ns['m']))
            else:
                texto = v.text if v is not None else ''
            linha[idx - 1] = texto or ''
        if linha:
            tabela.append([linha.get(i, '') for i in range(max(linha) + 1)])
    return tabela


def codigos_sao_identificadores(regs):
    """A coluna Código só nomeia o ponto quando distingue um ponto do outro (todos preenchidos e diferentes).
    Código repetido ('PC' em todas as linhas) é classe do ponto, não identificador: o nome é o da coluna Nome."""
    codigos = [(r['codigo'] or '').strip().lower() for r in regs]
    return bool(codigos) and all(codigos) and len(set(codigos)) == len(codigos)


# soluções de posicionamento com precisão de centímetros: fixa (RTK/PPK) e PPP (RTX, PPP). As demais (flutuante,
# simples, DGPS, autônoma, SBAS) e as que não reconheço ficam de fora do ajuste até o usuário confirmar.
SOLUCAO_PRECISA = re.compile(r'fix|rtk\s*fix|ppk|ppp|rtx|centerpoint', re.I)


def papel_inicial(solucao, prec_horizontal):
    """(papel, motivo) de um ponto recém-importado, pela solução do receptor e pela precisão horizontal informada."""
    if solucao and not SOLUCAO_PRECISA.search(solucao):
        return 'ignorar', 'solução %s' % solucao
    if prec_horizontal is not None and prec_horizontal > 0.10:
        return 'ignorar', 'precisão horizontal %.2f m' % prec_horizontal
    return 'controle', ''


def _registros_tabela(tabela):
    tabela = [r for r in tabela if any(c.strip() for c in r)]
    if not tabela:
        return [], False
    cab = tabela[0]
    tem_cabecalho = sum(1 for c in cab if c.strip() and not _e_num(c)) >= 2 or (len(cab) > 1 and not _e_num(cab[1]))
    regs = []
    if tem_cabecalho:
        idx = {k: _achar_coluna(cab, k) for k in COLS}
        geo = (idx['E'] is None or idx['N'] is None) and idx['lat'] is not None and idx['lon'] is not None
        cx, cy = ('lon', 'lat') if geo else ('E', 'N')
        faltando = [k for k in (cx, cy, 'H') if idx.get(k) is None]
        if faltando:
            raise ErroUsuario('Não reconheci as colunas %s no cabeçalho: %s. Renomeie as colunas (ex.: Nome, E, N, H ou Nome, Lat, Lon, H).'
                              % (', '.join(faltando), ' | '.join(cab)))
        campo = lambda linha, k: linha[idx[k]].strip() if idx.get(k) is not None and idx[k] < len(linha) else ''  # noqa: E731
        for i, linha in enumerate(tabela[1:], 1):
            try:
                x, y, z = _num(campo(linha, cx)), _num(campo(linha, cy)), _num(campo(linha, 'H'))
            except ValueError:
                continue
            regs.append({'nome': campo(linha, 'nome') or 'P%d' % i, 'codigo': campo(linha, 'codigo'), 'x': x, 'y': y, 'z': z,
                         'prec': [_num(campo(linha, k)) if _e_num(campo(linha, k)) else None for k in ('prec_e', 'prec_n', 'prec_v')],
                         'solucao': campo(linha, 'solucao')})
        return regs, geo
    # sem cabeçalho: [nome] x y z
    for i, linha in enumerate(tabela, 1):
        cel = [c for c in linha if c.strip()]
        if len(cel) >= 4 and not _e_num(cel[0]):
            nome, nums = cel[0], cel[1:4]
        elif len(cel) >= 3 and all(_e_num(c) for c in cel[:3]):
            nome, nums = 'P%d' % i, cel[:3]
        else:
            continue
        try:
            x, y, z = (_num(c) for c in nums)
        except ValueError:
            continue
        regs.append({'nome': nome, 'codigo': '', 'x': x, 'y': y, 'z': z, 'prec': [None] * 3, 'solucao': ''})
    geo = bool(regs) and all(abs(r['x']) <= 180 and abs(r['y']) <= 180 for r in regs)
    if geo:  # sem cabeçalho a ordem mais comum é latitude, longitude
        for r in regs:
            if abs(r['x']) <= 90 and abs(r['y']) > 90 or (abs(r['x']) <= 90 and abs(r['y']) <= 90 and r['x'] > r['y'] and r['y'] < -34):
                r['x'], r['y'] = r['y'], r['x']  # vira lon, lat
            elif abs(r['x']) <= 90 and abs(r['y']) <= 180:
                r['x'], r['y'] = r['y'], r['x']
    return regs, geo


def _registros_kml(texto):
    import xml.etree.ElementTree as ET
    raiz = ET.fromstring(re.sub(r'\sxmlns(:\w+)?="[^"]+"', '', texto, count=0).encode('utf-8'))
    regs = []
    for i, pm in enumerate(raiz.iter('Placemark'), 1):
        coord = pm.find('.//Point/coordinates')
        if coord is None or not coord.text:
            continue
        partes = [float(v) for v in coord.text.strip().split()[0].split(',')]
        nome = (pm.findtext('name') or 'P%d' % i).strip()
        regs.append({'nome': nome, 'codigo': '', 'x': partes[0], 'y': partes[1], 'z': partes[2] if len(partes) > 2 else 0.0,
                     'prec': [None] * 3, 'solucao': ''})
    return regs


def _registros_gpx(texto):
    import xml.etree.ElementTree as ET
    raiz = ET.fromstring(re.sub(r'\sxmlns(:\w+)?="[^"]+"', '', texto).encode('utf-8'))
    regs = []
    for i, w in enumerate(raiz.iter('wpt'), 1):
        regs.append({'nome': (w.findtext('name') or 'P%d' % i).strip(), 'codigo': '', 'x': float(w.get('lon')),
                     'y': float(w.get('lat')), 'z': float(w.findtext('ele') or 0), 'prec': [None] * 3, 'solucao': ''})
    return regs


def _registros_geojson(obj):
    regs, epsg = [], None
    nome_crs = ((obj.get('crs') or {}).get('properties') or {}).get('name', '')
    m = re.search(r'EPSG:+(\d+)', nome_crs)
    if m:
        epsg = int(m.group(1))
    feicoes = obj.get('features') or ([obj] if obj.get('type') == 'Feature' else [])
    for i, f in enumerate(feicoes, 1):
        g = f.get('geometry') or {}
        if g.get('type') != 'Point':
            continue
        c = g['coordinates']
        pr = {k.lower(): v for k, v in (f.get('properties') or {}).items()}
        nome = next((str(pr[k]) for k in ('nome', 'name', 'label', 'ponto', 'id') if pr.get(k) not in (None, '')), 'P%d' % i)
        z = c[2] if len(c) > 2 else next((float(pr[k]) for k in ('h', 'z', 'altitude', 'cota', 'alt') if _e_num(pr.get(k, ''))), 0.0)
        regs.append({'nome': nome, 'codigo': str(pr.get('codigo', pr.get('code', '')) or ''), 'x': float(c[0]), 'y': float(c[1]),
                     'z': float(z), 'prec': [None] * 3, 'solucao': ''})
    return regs, epsg


def _tabela_ods(bruto):
    import zipfile
    import xml.etree.ElementTree as ET
    t = '{urn:oasis:names:tc:opendocument:xmlns:table:1.0}'
    tx = '{urn:oasis:names:tc:opendocument:xmlns:text:1.0}'
    with zipfile.ZipFile(io.BytesIO(bruto)) as z:
        raiz = ET.fromstring(z.read('content.xml'))
    planilha = next(raiz.iter(t + 'table'))
    tabela = []
    for row in planilha.iter(t + 'table-row'):
        linha = []
        for c in row.findall(t + 'table-cell'):
            rep = min(int(c.get(t + 'number-columns-repeated', '1')), 50)
            valor = c.get('{urn:oasis:names:tc:opendocument:xmlns:office:1.0}value')
            texto = valor if valor is not None else ' '.join(''.join(p.itertext()) for p in c.findall(tx + 'p'))
            linha += [texto] * rep
        if any(v.strip() for v in linha):
            tabela.append(linha)
    return tabela


def _registros_sig(caminho):
    """Shapefile, GeoPackage, DXF, GML...: feições de ponto lidas com o fiona do ODM."""
    import fiona
    regs, epsg = [], None
    with fiona.open(caminho) as src:
        try:
            epsg = src.crs.to_epsg() if src.crs else None
        except Exception:  # noqa: BLE001
            epsg = None
        for i, f in enumerate(src, 1):
            g = f['geometry']
            if not g or g['type'] not in ('Point', 'MultiPoint', 'Point Z'):
                continue
            c = g['coordinates'] if g['type'] != 'MultiPoint' else g['coordinates'][0]
            pr = {k.lower(): v for k, v in dict(f['properties']).items()}
            nome = next((str(pr[k]) for k in ('nome', 'name', 'label', 'ponto', 'id', 'text', 'layer') if pr.get(k) not in (None, '')), 'P%d' % i)
            z = c[2] if len(c) > 2 else next((float(pr[k]) for k in ('h', 'z', 'altitude', 'cota', 'alt', 'elev') if _e_num(pr.get(k, ''))), 0.0)
            regs.append({'nome': nome, 'codigo': str(pr.get('codigo', '') or ''), 'x': float(c[0]), 'y': float(c[1]), 'z': float(z),
                         'prec': [None] * 3, 'solucao': str(pr.get('solucao', pr.get('solution', '')) or '')})
    if not regs:
        raise ErroUsuario('O arquivo não tem feições do tipo ponto.')
    return regs, epsg


def _registros_gcp_list(linhas):
    srs = location_srs(linhas[0])
    regs, marcas, por_xyz = [], {}, {}
    for l in linhas[1:]:
        p = l.split()
        if len(p) < 6:
            continue
        x, y, z, px, py, img = float(p[0]), float(p[1]), float(p[2]), float(p[3]), float(p[4]), p[5]
        chave = (round(x, 3), round(y, 3), round(z, 3))
        nome = p[6] if len(p) > 6 else por_xyz.get(chave) or 'GCP%d' % (len(por_xyz) + 1)
        if chave not in por_xyz:
            por_xyz[chave] = nome
            regs.append({'nome': nome, 'codigo': '', 'x': x, 'y': y, 'z': z, 'prec': [None] * 3, 'solucao': ''})
        marcas.setdefault(nome, []).append({'foto': img, 'x': px, 'y': py})
    return regs, srs, marcas


def location_srs(cabecalho):
    """EPSG de um cabeçalho de gcp_list (EPSG:xxxx, WGS84 UTM 24S ou proj4)."""
    from pyproj import CRS
    c = cabecalho.strip()
    m = re.match(r'(?i)^epsg:(\d+)$', c)
    if m:
        return int(m.group(1))
    m = re.match(r'(?i)^WGS84 UTM (\d+)([NS])$', c)
    if m:
        return (32700 if m.group(2).upper() == 'S' else 32600) + int(m.group(1))
    try:
        return CRS.from_user_input(c.strip("'")).to_epsg()
    except Exception:  # noqa: BLE001
        return None


def _ler_registros(caminho):
    """-> (registros, geo, epsg_do_arquivo, marcas_do_arquivo, formato)"""
    ext = os.path.splitext(caminho)[1].lower()
    with open(caminho, 'rb') as f:
        bruto = f.read()
    if ext == '.xlsx':
        regs, geo = _registros_tabela(_tabela_xlsx(bruto))
        return regs, geo, None, None, 'planilha Excel'
    if ext == '.ods':
        regs, geo = _registros_tabela(_tabela_ods(bruto))
        return regs, geo, None, None, 'planilha ODS'
    if ext in ('.shp', '.gpkg', '.dxf', '.gml', '.fgb', '.tab', '.mif'):
        regs, epsg = _registros_sig(caminho)
        geo = (epsg is None and all(abs(r['x']) <= 180 and abs(r['y']) <= 90 for r in regs)) or _e_geografico(epsg or 0)
        return regs, geo, epsg if not geo else (epsg or 4326), None, ext[1:].upper()
    if ext == '.xls':
        raise ErroUsuario('Arquivos .xls antigos não são lidos. No Excel, use "Salvar como" .xlsx ou .csv.')
    if ext == '.kmz':
        import zipfile
        with zipfile.ZipFile(io.BytesIO(bruto)) as z:
            kml = next(n for n in z.namelist() if n.lower().endswith('.kml'))
            return _registros_kml(_texto(z.read(kml))), True, 4326, None, 'KMZ'
    texto = _texto(bruto)
    if ext == '.kml' or '<kml' in texto[:500]:
        return _registros_kml(texto), True, 4326, None, 'KML'
    if ext == '.gpx' or '<gpx' in texto[:500]:
        return _registros_gpx(texto), True, 4326, None, 'GPX'
    if ext in ('.geojson', '.json') or texto.lstrip().startswith('{'):
        regs, epsg = _registros_geojson(json.loads(texto))
        geo = epsg in (None, 4326, 4674, 4618) and all(abs(r['x']) <= 180 and abs(r['y']) <= 90 for r in regs)
        return regs, geo, epsg, None, 'GeoJSON'
    linhas = [l for l in texto.splitlines() if l.strip() and not l.lstrip().startswith('#')]
    if not linhas:
        raise ErroUsuario('O arquivo está vazio.')
    srs = location_srs(linhas[0]) if re.match(r'(?i)^(epsg:\d+|wgs84 utm|\+proj)', linhas[0].strip()) else None
    if srs:
        regs, srs, marcas = _registros_gcp_list(linhas)
        geo = srs in (4326, 4674)
        return regs, geo, srs, marcas, 'gcp_list do ODM'
    regs, geo = _registros_tabela(_tabela_de_linhas(linhas))
    return regs, geo, None, None, 'texto/CSV'


def _epsg_sirgas_utm(lat, lon):
    zona = int((lon + 180) // 6) + 1
    if lat < 0 and 18 <= zona <= 25:
        return 31960 + zona  # SIRGAS 2000 / UTM 18S..25S = 31978..31985
    if lat >= 0 and 18 <= zona <= 22:
        return 31954 + zona  # SIRGAS 2000 / UTM 18N..22N = 31972..31976
    return (32700 if lat < 0 else 32600) + zona


def _centro_fotos(projeto):
    fotos = ler_fotos(projeto) or {}
    if not fotos:
        return None
    return statistics.median(v['lat'] for v in fotos.values()), statistics.median(v['lon'] for v in fotos.values())


def _e_geografico(epsg):
    from pyproj import CRS
    try:
        return CRS.from_epsg(epsg).is_geographic
    except Exception:  # noqa: BLE001
        return False


def importar_gcp(projeto, caminho, epsg='auto'):
    caminho = (caminho or '').strip().strip('"')
    if not os.path.isfile(caminho):
        raise ErroUsuario('Arquivo não encontrado: %s' % caminho)
    regs, geo, epsg_arq, marcas_arq, formato = _ler_registros(caminho)
    if not regs:
        raise ErroUsuario('Nenhum ponto com coordenadas foi encontrado no arquivo (%s).' % formato)
    avisos = []
    centro = _centro_fotos(projeto)
    escolhido = None if str(epsg) in ('auto', '', 'None') else int(epsg)

    if geo or (escolhido and _e_geografico(escolhido)):
        src = escolhido if escolhido and _e_geografico(escolhido) else 4674
        lat0, lon0 = statistics.median(r['y'] for r in regs), statistics.median(r['x'] for r in regs)
        destino = escolhido if escolhido and not _e_geografico(escolhido) else _epsg_sirgas_utm(lat0, lon0)
        tr = Transformer.from_crs('EPSG:%d' % src, 'EPSG:%d' % destino, always_xy=True)
        for r in regs:
            r['x'], r['y'] = tr.transform(r['x'], r['y'])
        avisos.append('Coordenadas geográficas convertidas para EPSG:%d (UTM).' % destino)
        if formato in ('KML', 'KMZ', 'GPX'):
            avisos.append('Atenção: em %s a altitude costuma ser elipsoidal ou aproximada. Confira as altitudes.' % formato)
        epsg_final = destino
    else:
        epsg_final = escolhido or epsg_arq or (_epsg_sirgas_utm(*centro) if centro else 31984)
        if not escolhido and not epsg_arq:
            avisos.append('Sistema detectado pela posição das fotos: EPSG:%d.' % epsg_final)

    # confere se os pontos caem perto do voo; se não, tenta inverter E/N
    if centro:
        para_utm = Transformer.from_crs('EPSG:4326', 'EPSG:%d' % epsg_final, always_xy=True)
        ce, cn = para_utm.transform(centro[1], centro[0])
        dist = lambda xs: statistics.median(math.hypot(x - ce, y - cn) for x, y in xs)  # noqa: E731
        d_normal = dist((r['x'], r['y']) for r in regs)
        d_trocado = dist((r['y'], r['x']) for r in regs)
        if d_trocado < d_normal and d_trocado < 20000:
            for r in regs:
                r['x'], r['y'] = r['y'], r['x']
            avisos.append('As colunas Norte e Leste estavam invertidas no arquivo e foram corrigidas.')
            d_normal = d_trocado
        if d_normal > 20000:
            avisos.append('Os pontos ficam a %.0f km do voo. Confira o sistema de coordenadas.' % (d_normal / 1000))

    para_wgs = Transformer.from_crs('EPSG:%d' % epsg_final, 'EPSG:4326', always_xy=True)
    pontos, usados = [], set()
    codigos_identificam = codigos_sao_identificadores(regs)
    for r in regs:
        rotulo = r['codigo'] if codigos_identificam and r['codigo'].lower() != r['nome'].lower() and len(r['codigo']) <= 12 else r['nome']
        base, k = rotulo, 2
        while rotulo in usados:
            rotulo = '%s_%d' % (base, k)
            k += 1
        usados.add(rotulo)
        pe, pn, pv = r['prec']
        ph = math.hypot(pe, pn) if pe is not None and pn is not None else None
        papel, motivo = papel_inicial(r['solucao'], ph)
        lon, lat = para_wgs.transform(r['x'], r['y'])
        pontos.append({'nome': rotulo, 'nome_original': r['nome'], 'E': r['x'], 'N': r['y'], 'H': r['z'],
                       'lat': lat, 'lon': lon, 'prec_h': ph, 'prec_v': pv, 'solucao': r['solucao'],
                       'papel': papel, 'motivo': motivo})
    fotos_proj = set(os.listdir(pasta(projeto, 'images')))

    def aplicar(estado):
        nomes = {p['nome'] for p in pontos}
        estado['epsg'] = epsg_final
        estado['pontos'] = pontos
        estado['arquivo_gcp'] = caminho
        estado['marcas'] = {k: v for k, v in estado['marcas'].items() if k in nomes}
        for nome, lista in (marcas_arq or {}).items():
            validas = [m for m in lista if m['foto'] in fotos_proj]
            if validas and nome in nomes:
                atuais = {m['foto']: m for m in estado['marcas'].get(nome, [])}
                atuais.update({m['foto']: m for m in validas})
                estado['marcas'][nome] = list(atuais.values())
    estado = alterar_gcp(projeto, 'Importar %s (%d pontos)' % (os.path.basename(caminho), len(pontos)), aplicar)
    n_marcas = sum(len(v) for v in (marcas_arq or {}).values())
    if marcas_arq:
        avisos.append('%d marcações nas fotos importadas do arquivo.' % n_marcas)
    return {'estado': estado, 'avisos': avisos, 'formato': formato}


# ---------------------------------------------------------------- pontos de controle: edição e desfazer

def _instantaneo(estado):
    import copy
    return copy.deepcopy({k: estado.get(k) for k in ('pontos', 'marcas', 'vies', 'epsg', 'arquivo_gcp')})


def alterar_gcp(projeto, descricao, funcao):
    """Aplica uma alteração nos pontos/marcações guardando o estado anterior para desfazer."""
    with trava(projeto):
        estado = ler_estado(projeto)
        caminho = pasta(projeto, 'studio_desfazer.json')
        pilhas = _ler_json(caminho, None) or {'desfazer': [], 'refazer': []}
        antes = _instantaneo(estado)
        funcao(estado)
        if ler_fotos(projeto):
            _recalcular_vies(estado, _camera_utm(projeto, estado['epsg']))
        pilhas['desfazer'] = (pilhas['desfazer'] + [{'descricao': descricao, 'estado': antes}])[-60:]
        pilhas['refazer'] = []
        salvar_estado(projeto, estado)
        with open(caminho, 'w', encoding='utf-8') as f:
            json.dump(pilhas, f, ensure_ascii=False)
    return estado


def desfazer(projeto, refazer=False):
    with trava(projeto):
        caminho = pasta(projeto, 'studio_desfazer.json')
        pilhas = _ler_json(caminho, None) or {'desfazer': [], 'refazer': []}
        origem, destino = ('refazer', 'desfazer') if refazer else ('desfazer', 'refazer')
        if not pilhas[origem]:
            raise ErroUsuario('Nada para %s.' % ('refazer' if refazer else 'desfazer'))
        item = pilhas[origem].pop()
        estado = ler_estado(projeto)
        pilhas[destino].append({'descricao': item['descricao'], 'estado': _instantaneo(estado)})
        estado.update(item['estado'])
        salvar_estado(projeto, estado)
        with open(caminho, 'w', encoding='utf-8') as f:
            json.dump(pilhas, f, ensure_ascii=False)
    return estado, ('Refeito: ' if refazer else 'Desfeito: ') + item['descricao']


def info_desfazer(projeto):
    pilhas = _ler_json(pasta(projeto, 'studio_desfazer.json'), None) or {'desfazer': [], 'refazer': []}
    return {'desfazer': pilhas['desfazer'][-1]['descricao'] if pilhas['desfazer'] else None,
            'refazer': pilhas['refazer'][-1]['descricao'] if pilhas['refazer'] else None}


def _achar_ponto(estado, nome):
    p = next((p for p in estado['pontos'] if p['nome'] == nome), None)
    if not p:
        raise ErroUsuario('Ponto "%s" não encontrado.' % nome)
    return p


def definir_papel(projeto, nome, papel):
    if papel not in ('controle', 'checagem', 'ignorar'):
        raise ErroUsuario('Uso inválido.')
    return alterar_gcp(projeto, '%s como %s' % (nome, papel), lambda e: _achar_ponto(e, nome).update(papel=papel, motivo=''))


def salvar_ponto(projeto, dados):
    """Cria (sem 'original') ou edita um ponto: nome, E, N, H no sistema do projeto."""
    nome = (dados.get('nome') or '').strip()
    if not nome or re.search(r'\s', nome):
        raise ErroUsuario('O nome do ponto não pode ficar vazio nem ter espaços.')
    try:
        E, N, H = _num(dados.get('E')), _num(dados.get('N')), _num(dados.get('H'))
    except (ValueError, TypeError):
        raise ErroUsuario('Coordenadas inválidas.')
    original = dados.get('original')

    def aplicar(estado):
        if any(p['nome'] == nome for p in estado['pontos']) and nome != original:
            raise ErroUsuario('Já existe um ponto chamado "%s".' % nome)
        lon, lat = Transformer.from_crs('EPSG:%d' % estado['epsg'], 'EPSG:4326', always_xy=True).transform(E, N)
        if original:
            p = _achar_ponto(estado, original)
            p.update(nome=nome, E=E, N=N, H=H, lat=lat, lon=lon)
            if nome != original and original in estado['marcas']:
                estado['marcas'][nome] = estado['marcas'].pop(original)
        else:
            estado['pontos'].append({'nome': nome, 'nome_original': nome, 'E': E, 'N': N, 'H': H, 'lat': lat, 'lon': lon,
                                     'prec_h': None, 'prec_v': None, 'solucao': '', 'papel': 'controle', 'motivo': 'digitado'})
    return alterar_gcp(projeto, ('Editar %s' % original) if original else ('Adicionar %s' % nome), aplicar)


def excluir_ponto(projeto, nome):
    def aplicar(estado):
        _achar_ponto(estado, nome)
        estado['pontos'] = [p for p in estado['pontos'] if p['nome'] != nome]
        estado['marcas'].pop(nome, None)
    return alterar_gcp(projeto, 'Excluir %s' % nome, aplicar)


def limpar_marcas(projeto, nome):
    return alterar_gcp(projeto, 'Limpar marcações de %s' % nome, lambda e: e['marcas'].pop(nome, None))


def exportar_gcp(projeto, tipo):
    estado = ler_estado(projeto)
    if tipo == 'csv':
        linhas = ['nome;E;N;H;uso;marcacoes;lat;lon']
        for p in estado['pontos']:
            linhas.append('%s;%.4f;%.4f;%.4f;%s;%d;%.8f;%.8f' % (p['nome'], p['E'], p['N'], p['H'], p['papel'],
                                                                 len(estado['marcas'].get(p['nome'], [])), p['lat'], p['lon']))
        return '\n'.join(linhas) + '\n'
    linhas = ['EPSG:%d' % estado['epsg']]
    pontos = {p['nome']: p for p in estado['pontos'] if p['papel'] != 'ignorar'}
    for nome, marcas in estado['marcas'].items():
        if nome in pontos:
            p = pontos[nome]
            linhas += ['%.4f %.4f %.4f %.2f %.2f %s %s' % (p['E'], p['N'], p['H'], m['x'], m['y'], m['foto'], nome) for m in marcas]
    return '\n'.join(linhas) + '\n'


def _camera_utm(projeto, epsg):
    fotos = ler_fotos(projeto) or {}
    tr = Transformer.from_crs('EPSG:4326', 'EPSG:%d' % epsg, always_xy=True)
    saida = {}
    for n, v in fotos.items():
        e, nn = tr.transform(v['lon'], v['lat'])
        saida[n] = dict(v, E=e, N=nn)
    return saida


def _projetar(cam, E, N, H, vies):
    """Posição aproximada (px, py) do ponto na foto, modelo de câmera nadiral."""
    if cam.get('alt') is None or (cam.get('pitch') is not None and cam['pitch'] > -80):
        return None
    hc = cam['alt'] - H
    if hc < 5:
        return None
    dE = E - (cam['E'] + vies[0])
    dN = N - (cam['N'] + vies[1])
    psi = math.radians(cam['yaw'] or 0.0)
    frente = dE * math.sin(psi) + dN * math.cos(psi)
    direita = dE * math.cos(psi) - dN * math.sin(psi)
    px = cam['w'] / 2 + direita * cam['fpx'] / hc
    py = cam['h'] / 2 - frente * cam['fpx'] / hc
    return px, py


def _vies_de_marca(cam, ponto, px, py):
    """Deslocamento do GPS da câmera implícito numa marcação (para melhorar as previsões)."""
    hc = cam['alt'] - ponto['H']
    psi = math.radians(cam['yaw'] or 0.0)
    direita = (px - cam['w'] / 2) * hc / cam['fpx']
    frente = -(py - cam['h'] / 2) * hc / cam['fpx']
    dE = direita * math.cos(psi) + frente * math.sin(psi)
    dN = -direita * math.sin(psi) + frente * math.cos(psi)
    return (ponto['E'] - dE) - cam['E'], (ponto['N'] - dN) - cam['N']


def candidatos(projeto, nome_ponto):
    estado = ler_estado(projeto)
    ponto = next((p for p in estado['pontos'] if p['nome'] == nome_ponto), None)
    if not ponto:
        raise ErroUsuario('Ponto não encontrado.')
    cams = _camera_utm(projeto, estado['epsg'])
    marcas = {m['foto']: m for m in estado['marcas'].get(nome_ponto, [])}
    permitidas = fotos_permitidas(projeto, estado)
    saida = []
    for n, cam in cams.items():
        if permitidas is not None and n not in permitidas and n not in marcas:
            continue
        p = _projetar(cam, ponto['E'], ponto['N'], ponto['H'], estado['vies'])
        if not p:
            continue
        px, py = p
        margem = 0.03
        if -margem * cam['w'] < px < cam['w'] * (1 + margem) and -margem * cam['h'] < py < cam['h'] * (1 + margem):
            dist = math.hypot(px / cam['w'] - 0.5, py / cam['h'] - 0.5)
            saida.append({'foto': n, 'px': round(px), 'py': round(py), 'w': cam['w'], 'h': cam['h'],
                          'dist': dist, 'marcada': n in marcas,
                          'mx': marcas[n]['x'] if n in marcas else None,
                          'my': marcas[n]['y'] if n in marcas else None})
    saida.sort(key=lambda c: (not c['marcada'], c['dist']))
    return {'ponto': ponto, 'candidatos': saida}


def _recalcular_vies(estado, cams):
    amostras = []
    pontos = {p['nome']: p for p in estado['pontos']}
    for nome, marcas in estado['marcas'].items():
        if nome not in pontos:
            continue
        for m in marcas:
            cam = cams.get(m['foto'])
            if cam and cam.get('alt') is not None:
                amostras.append(_vies_de_marca(cam, pontos[nome], m['x'], m['y']))
    if amostras:
        estado['vies'] = [statistics.median(a[0] for a in amostras), statistics.median(a[1] for a in amostras)]
    else:
        estado['vies'] = [0.0, 0.0]


def marcar(projeto, nome_ponto, foto, x, y, remover=False):
    def aplicar(estado):
        _achar_ponto(estado, nome_ponto)
        lista = [m for m in estado['marcas'].get(nome_ponto, []) if m['foto'] != foto]
        if not remover:
            lista.append({'foto': foto, 'x': round(float(x), 2), 'y': round(float(y), 2)})
        estado['marcas'][nome_ponto] = lista
    desc = ('Remover marcação de %s em %s' if remover else 'Marcar %s em %s') % (nome_ponto, foto)
    return alterar_gcp(projeto, desc, aplicar)


def roi_ativa(estado):
    return bool(estado.get('roi') and estado['parametros'].get('usar_roi'))


def pontos_na_roi(estado, tolerancia_m=2.0):
    """Nomes dos pontos dentro da área de interesse (todos, se não houver área ativa)."""
    if not roi_ativa(estado):
        return {p['nome'] for p in estado['pontos']}
    from shapely.geometry import Point, Polygon
    roi = estado['roi']
    tr = Transformer.from_crs('EPSG:4326', 'EPSG:%d' % _utm_local(roi[0][0], roi[0][1]), always_xy=True)
    poli = Polygon([tr.transform(lon, lat) for lat, lon in roi]).buffer(tolerancia_m)
    return {p['nome'] for p in estado['pontos'] if poli.contains(Point(*tr.transform(p['lon'], p['lat'])))}


def fotos_permitidas(projeto, estado):
    """Fotos que entram nos próximos passos: as que enxergam a área de interesse, ou todas."""
    if roi_ativa(estado) and estado['parametros'].get('roi_filtrar_fotos'):
        return set(analisar_roi(projeto, estado['roi'])['dentro'])
    return None  # sem filtro


def anotar_pontos(projeto, estado):
    """Marca, só para exibição, quais pontos estão dentro da área de interesse."""
    dentro = pontos_na_roi(estado)
    for p in estado['pontos']:
        p['na_roi'] = p['nome'] in dentro
    return estado


def escrever_gcp_list(projeto, estado):
    linhas = ['EPSG:%d' % estado['epsg']]
    pontos = {p['nome']: p for p in estado['pontos'] if p['papel'] == 'controle'}
    for nome, marcas in estado['marcas'].items():
        p = pontos.get(nome)
        if not p:
            continue
        for m in marcas:
            linhas.append('%.4f %.4f %.4f %.2f %.2f %s %s' % (p['E'], p['N'], p['H'], m['x'], m['y'], m['foto'], nome))
    with open(pasta(projeto, 'gcp_list.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(linhas) + '\n')
    return len(linhas) - 1


ANGULO_MINIMO = 15.0  # graus entre os raios das fotos de um ponto (abaixo disso a altitude fica mal determinada)


def angulo_marcacoes(fotos, ponto, marcas):
    """Maior ângulo entre os raios câmera→ponto das fotos marcadas, pela posição GPS das fotos e pela
    altura de voo. Fotos vizinhas da mesma faixa dão raios quase paralelos (ex.: 3 fotos seguidas ≈ 9°)."""
    vet = []
    for m in marcas:
        f = (fotos or {}).get(m['foto'])
        if not f or f.get('lat') is None:
            continue
        h = f.get('rel') or 100.0
        dx = (ponto['lon'] - f['lon']) * 111320.0 * math.cos(math.radians(ponto['lat']))
        dy = (ponto['lat'] - f['lat']) * 110540.0
        v = (dx, dy, -h)
        n = math.sqrt(sum(c * c for c in v))
        vet.append(tuple(c / n for c in v))
    if len(vet) < 2:
        return None
    return max(math.degrees(math.acos(max(-1.0, min(1.0, sum(a * b for a, b in zip(u, w))))))
               for i, u in enumerate(vet) for w in vet[i + 1:])


def situacao_gcp(estado, fotos=None):
    dentro = pontos_na_roi(estado)
    controle = [p for p in estado['pontos'] if p['papel'] == 'controle' and p['nome'] in dentro]
    marcados = [p for p in controle if len(estado['marcas'].get(p['nome'], [])) >= 3]
    avisos = []
    if estado['pontos'] and len(marcados) < 3:
        avisos.append('Marque pelo menos 3 pontos de controle em 3 ou mais fotos cada (ideal: 5+ fotos).')
    fracos = []
    for p in [q for q in estado['pontos'] if q['papel'] in ('controle', 'checagem') and q['nome'] in dentro]:
        marcas = estado['marcas'].get(p['nome'], [])
        n = len(marcas)
        if 0 < n < 3:
            avisos.append('%s tem só %d marcação(ões); use 3 ou mais.' % (p['nome'], n))
        elif n >= 3 and fotos:
            ang = angulo_marcacoes(fotos, p, marcas)
            if ang is not None and ang < ANGULO_MINIMO:
                fracos.append('%s (%.0f°)' % (p['nome'], ang))
    if fracos:
        avisos.append('Geometria fraca em %s: as fotos marcadas são vizinhas e os raios quase paralelos, o que deixa a altitude '
                      'do ponto mal determinada. Marque também fotos de faixas vizinhas (ideal: 5+ fotos, ângulo de %d° ou mais).'
                      % (', '.join(fracos), ANGULO_MINIMO))
    checagem = [p for p in estado['pontos'] if p['papel'] == 'checagem' and p['nome'] in dentro]
    return {'controle': len(controle), 'prontos': len(marcados), 'avisos': avisos,
            'checagem': len(checagem), 'checagem_prontos': sum(1 for p in checagem if len(estado['marcas'].get(p['nome'], [])) >= 3)}


# ---------------------------------------------------------------- recorte de foto

def _arquivo_foto(projeto, foto):
    nome = os.path.basename(foto)
    for sub in ('images', FORA_DA_AREA):  # durante um processamento com ROI parte das fotos fica separada
        c = pasta(projeto, sub, nome)
        if os.path.isfile(c):
            return c
    raise ErroUsuario('Foto não encontrada.')


_fotos_abertas = {}  # caminho -> (mtime, imagem RGB em resolução total); as 3 últimas usadas no visor
_trava_fotos = threading.Lock()


def _foto_inteira(caminho):
    """Foto decodificada em memória: arrastar/zoom no visor pede vários recortes da mesma foto seguidos."""
    mt = os.path.getmtime(caminho)
    with _trava_fotos:
        item = _fotos_abertas.pop(caminho, None)
        if item and item[0] == mt:
            _fotos_abertas[caminho] = item  # volta para o fim (mais recente)
            return item[1]
    im = Image.open(caminho)
    im = im.convert('RGB')
    with _trava_fotos:
        _fotos_abertas[caminho] = (mt, im)
        while len(_fotos_abertas) > 3:
            _fotos_abertas.pop(next(iter(_fotos_abertas)))
    return im


def recorte_foto(projeto, foto, cx, cy, tam, saida):
    caminho = _arquivo_foto(projeto, foto)
    saida = max(16, min(int(saida), 2048))
    fator = 1
    while fator * 2 <= tam / max(saida, 1) and fator < 8:
        fator *= 2
    if fator > 1:  # visão afastada: decodifica a foto já reduzida (rápido)
        im = Image.open(caminho)
        W = im.size[0]
        im.draft('RGB', (im.size[0] // fator, im.size[1] // fator))
        im = im.convert('RGB')
    else:  # perto: usa a foto inteira guardada em memória
        im = _foto_inteira(caminho)
        W = im.size[0]
    escala = W / im.size[0]
    meio = tam / 2
    caixa = [(cx - meio) / escala, (cy - meio) / escala, (cx + meio) / escala, (cy + meio) / escala]
    rec = im.crop(tuple(round(v) for v in caixa))
    if rec.size != (saida, saida):
        rec = rec.resize((saida, saida), Image.LANCZOS if saida < rec.size[0] else Image.NEAREST)
    buf = io.BytesIO()
    rec.save(buf, 'JPEG', quality=88)
    return buf.getvalue()


def miniatura_foto(projeto, foto, lado):
    im = Image.open(_arquivo_foto(projeto, foto))
    im.draft('RGB', (lado * 2, lado * 2))
    im = ImageOps.contain(im.convert('RGB'), (lado, lado))
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=82)
    return buf.getvalue()


# ---------------------------------------------------------------- área de interesse (ROI)

def _utm_local(lat, lon):
    zona = int((lon + 180) // 6) + 1
    return (32700 if lat < 0 else 32600) + zona


def _pegada(cam, tr):
    """Polígono aproximado do terreno coberto pela foto (coordenadas UTM locais)."""
    from shapely.geometry import Point, Polygon
    e, n = tr.transform(cam['lon'], cam['lat'])
    rel = cam.get('rel')
    if cam.get('alt') is None or not rel or rel < 5:
        return Point(e, n).buffer(30)
    if cam.get('pitch') is not None and cam['pitch'] > -80:
        return Point(e, n).buffer(rel * 1.5)  # oblíqua: vê longe na direção do apontamento
    psi = math.radians(cam['yaw'] or 0.0)
    cantos = []
    for px, py in ((0, 0), (cam['w'], 0), (cam['w'], cam['h']), (0, cam['h'])):
        direita = (px - cam['w'] / 2) * rel / cam['fpx']
        frente = -(py - cam['h'] / 2) * rel / cam['fpx']
        cantos.append((e + direita * math.cos(psi) + frente * math.sin(psi),
                       n - direita * math.sin(psi) + frente * math.cos(psi)))
    return Polygon(cantos)


def analisar_roi(projeto, roi):
    """Área em hectares e fotos que enxergam a área de interesse."""
    from shapely.geometry import Polygon
    fotos = ler_fotos(projeto) or {}
    imgs = pasta(projeto, 'images')
    todas = {f for f in os.listdir(imgs) if e_foto(f)}
    fora = pasta(projeto, FORA_DA_AREA)
    if os.path.isdir(fora):
        todas |= {f for f in os.listdir(fora) if e_foto(f)}
    todas = sorted(todas)
    if not roi or len(roi) < 3:
        return {'area_ha': None, 'dentro': todas, 'total': len(todas)}
    epsg = _utm_local(roi[0][0], roi[0][1])
    tr = Transformer.from_crs('EPSG:4326', 'EPSG:%d' % epsg, always_xy=True)
    poli = Polygon([tr.transform(lon, lat) for lat, lon in roi]).buffer(0)
    dentro = [f for f in todas if f not in fotos or _pegada(fotos[f], tr).intersects(poli)]
    return {'area_ha': poli.area / 10000, 'dentro': dentro, 'total': len(todas)}


def salvar_roi(projeto, roi):
    if roi is not None:
        if len(roi) < 3:
            raise ErroUsuario('A área de interesse precisa de pelo menos 3 vértices.')
        roi = [[float(a), float(b)] for a, b in roi]
    with trava(projeto):
        estado = ler_estado(projeto)
        estado['roi'] = roi
        salvar_estado(projeto, estado)
    return resumo_roi(projeto, estado)


def resumo_roi(projeto, estado=None):
    estado = estado or ler_estado(projeto)
    r = analisar_roi(projeto, estado.get('roi'))
    return {'roi': estado.get('roi'), 'area_ha': r['area_ha'], 'fotos_dentro': len(r['dentro']), 'fotos_total': r['total']}


# ---------------------------------------------------------------- processamento (executor independente)

def _ler_json(caminho, padrao=None):
    for _ in range(5):
        try:
            with open(caminho, encoding='utf-8') as f:
                return json.load(f)
        except FileNotFoundError:
            return padrao
        except (ValueError, PermissionError):
            time.sleep(0.05)
    return padrao


def _criacao_processo(pid):
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, int(pid))
    if not h:
        return None
    try:
        c, e, kk, u = (wintypes.FILETIME() for _ in range(4))
        if not k.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kk), ctypes.byref(u)):
            return None
        codigo = wintypes.DWORD()
        k.GetExitCodeProcess(h, ctypes.byref(codigo))
        if codigo.value != 259:  # STILL_ACTIVE
            return None
        return (c.dwHighDateTime << 32) | c.dwLowDateTime
    finally:
        k.CloseHandle(h)


def _executor_vivo(st):
    """O executor deste status ainda está rodando? (PID + horário de criação, contra reuso de PID)"""
    if not st or not st.get('executor_pid'):
        return False
    criacao = _criacao_processo(st['executor_pid'])
    return criacao is not None and (st.get('executor_criacao') in (None, criacao))


def status_execucao(projeto):
    """Lê o status gravado pelo executor e corrige o caso de o PC ter desligado no meio."""
    caminho = pasta(projeto, 'studio_status.json')
    st = _ler_json(caminho)
    if st and st.get('estado') in ('preparando', 'rodando') and not _executor_vivo(st):
        time.sleep(0.5)
        st = _ler_json(caminho)
        if st and st.get('estado') in ('preparando', 'rodando') and not _executor_vivo(st):
            st['estado'] = 'interrompido'
            st['fim'] = st.get('fim') or time.time()
            tmp = caminho + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(st, f, ensure_ascii=False, indent=1)
            os.replace(tmp, caminho)
            _restaurar_fotos(projeto)
    return st


def _restaurar_fotos(projeto):
    fora = pasta(projeto, FORA_DA_AREA)
    if not os.path.isdir(fora):
        return
    for n in os.listdir(fora):
        a, b = os.path.join(fora, n), pasta(projeto, 'images', n)
        if not os.path.exists(b):
            os.replace(a, b)
    try:
        os.rmdir(fora)
    except OSError:
        pass


def rodando(projeto):
    st = status_execucao(projeto)
    return bool(st and st.get('estado') in ('preparando', 'rodando'))


def projeto_rodando():
    for nome in nomes_projetos():
        if disponivel(nome) and rodando(nome):
            return nome
    return None


def iniciar_processamento(projeto, parametros):
    outro = projeto_rodando()
    if outro == projeto:
        raise ErroUsuario('Este projeto já está processando.')
    if outro:
        raise ErroUsuario('O projeto "%s" está processando. Aguarde terminar (o computador não aguenta dois).' % outro)
    retomar = bool(parametros.get('retomar'))
    with trava(projeto):
        estado = ler_estado(projeto)
        estado['parametros'].update({k: v for k, v in parametros.items() if k in estado_padrao(projeto)['parametros']})
        salvar_estado(projeto, estado)
    par = estado['parametros']
    # o ODM recebe a pasta-mãe e o nome: vale para projetos na pasta padrão e para os movidos
    args = ['--project-path', os.path.dirname(pasta(projeto)), projeto, '--max-concurrency', str(max(1, (os.cpu_count() or 4) - 2)),
            '--cog', '--build-overviews'] + PERFIS[par['perfil']]
    if par.get('gpu_extracao'):
        args += ['--feature-type', 'sift']  # SIFT na placa de vídeo (popsift) em vez do DSPSIFT no processador
    if par.get('dsm'):
        args.append('--dsm')
    if par.get('dtm'):
        args.append('--dtm')

    # resolução (cm/pixel). O ODM limita pelo GSD do voo e usa uma só resolução para MDS e MDT:
    # roda na mais fina das duas e o executor reamostra a outra no fim.
    res = dict(resolucoes_sugeridas(resumo_fotos(projeto).get('gsd_cm')))
    res.update({k: float(par[k]) for k in ('res_orto', 'res_mds', 'res_mdt') if par.get(k)})
    args += ['--orthophoto-resolution', '%g' % res['res_orto']]
    dems = [res[k] for k, ligado in (('res_mds', par.get('dsm')), ('res_mdt', par.get('dtm'))) if ligado]
    dem_odm = min(dems) if dems else None
    if dem_odm:
        args += ['--dem-resolution', '%g' % dem_odm]

    # classificação do solo (o ODM sempre classifica quando há MDT)
    smrf = dict(TERRENOS.get(par.get('terreno')) or TERRENOS['aberto'])
    if par.get('terreno') == 'personalizado' and par.get('smrf'):
        smrf.update({k: float(v) for k, v in par['smrf'].items() if k in ('scalar', 'slope', 'threshold', 'window')})
    if par.get('dtm') or par.get('pc_classify'):
        args += ['--pc-classify', '--smrf-scalar', '%g' % smrf['scalar'], '--smrf-slope', '%g' % smrf['slope'],
                 '--smrf-threshold', '%g' % smrf['threshold'], '--smrf-window', '%g' % smrf['window']]
        # --pc-rectify não é usado: no Windows o ODM 3.6.2 falha nessa etapa (caminho com "\" montado
        # dentro de um JSON em ground_rectification/io/las_io.py) e segue sem retificar.
    csf = (TERRENOS.get(par.get('terreno')) or TERRENOS['urbano'])['csf']
    pos = {'dem_odm_cm': dem_odm, 'mds_cm': res['res_mds'] if par.get('dsm') else None,
           'mdt_cm': res['res_mdt'] if par.get('dtm') else None,
           'solo_laz': bool(par.get('solo_laz') and (par.get('dtm') or par.get('pc_classify')) and par['perfil'] != 'rapido'),
           'mdt_csf': csf if par.get('dtm') and par.get('mdt_metodo', 'csf') == 'csf' else None,
           'bin': os.path.join(APP, 'SuperBuild', 'install', 'bin')}

    # área de interesse
    limpar_lixo_mac(projeto)
    usar_roi = bool(par.get('usar_roi') and estado.get('roi'))
    roi_info = analisar_roi(projeto, estado.get('roi') if usar_roi else None)
    excluir = []
    if usar_roi:
        geo = {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'properties': {}, 'geometry': {
            'type': 'Polygon', 'coordinates': [[[lon, lat] for lat, lon in estado['roi']] + [[estado['roi'][0][1], estado['roi'][0][0]]]]}}]}
        caminho_roi = pasta(projeto, 'studio_roi.geojson')
        with open(caminho_roi, 'w', encoding='utf-8') as f:
            json.dump(geo, f)
        args += ['--boundary', caminho_roi, '--crop', '0']
        if par.get('roi_filtrar_fotos'):
            if len(roi_info['dentro']) < 5:
                raise ErroUsuario('Só %d fotos cobrem a área de interesse. Aumente a área.' % len(roi_info['dentro']))
            dentro = set(roi_info['dentro'])
            excluir = [f for f in os.listdir(pasta(projeto, 'images')) if e_foto(f) and f not in dentro]
    usadas = roi_info['total'] - len(excluir)
    if par.get('so_ajuste'):
        # só alinhamento e ajuste das câmeras (aerotriangulação): é tudo o que a análise de precisão usa
        args += ['--end-with', 'opensfm']

    # nitidez das bordas do ortomosaico (malha 2,5D e nuvem densa) e modelo 3D opcional
    fotos_ok = None
    if usar_roi and par.get('roi_filtrar_fotos'):
        fotos_ok = set(roi_info['dentro'])
    plano = plano_bordas(projeto, par, fotos_ok, roi_info.get('area_ha') if usar_roi else None)
    extra = list(plano['args'])
    if '--skip-3dmodel' in extra:
        extra.remove('--skip-3dmodel')
        args.append('--skip-3dmodel')
    elif par.get('orto_malha_3d'):
        # ortomosaico a partir da malha 3D completa (paredes mais retas) em vez da malha 2,5D; exige o modelo 3D
        args.append('--use-3dmesh')
    for i in range(0, len(extra), 2):  # o ODM usa o último valor repetido; tira o do perfil para o registro ficar claro
        if extra[i] in args:
            j = args.index(extra[i])
            del args[j:j + 2]
        args += extra[i:i + 2]

    # pontos de controle (só marcações em fotos que serão usadas)
    gcp = pasta(projeto, 'gcp_list.txt')
    n_gcp = 0
    # só pontos de checagem (ou ignorados) = nada a ajustar: processa sem controle em vez de exigir 3 marcações
    if par.get('usar_gcp') and any(p['papel'] == 'controle' for p in estado['pontos']):
        fora = set(excluir)
        dentro_roi = pontos_na_roi(estado) if usar_roi else {p['nome'] for p in estado['pontos']}
        est_gcp = dict(estado, marcas={k: [m for m in v if m['foto'] not in fora]
                                       for k, v in estado['marcas'].items() if k in dentro_roi})
        # O ODM ajusta o modelo inteiro aos pontos de controle: com menos de 3 pontos distintos não há como
        # calcular escala e rotação, e ele segue assim mesmo (o modelo "colapsa" no ponto). Bloquear aqui.
        controle = {p['nome'] for p in estado['pontos'] if p['papel'] == 'controle'}
        bons = sorted(k for k, v in est_gcp['marcas'].items() if k in controle and len(v) >= 3)
        if len(bons) < 3:
            fora_roi = len(controle - dentro_roi) if usar_roi else 0
            raise ErroUsuario(
                'Pontos de controle insuficientes: %d ponto(s) marcado(s) em 3 ou mais fotos (%s). São necessários pelo menos 3, '
                'bem distribuídos (ideal: 5 ou mais). %s Marque mais pontos no passo 3 ou desligue "Usar pontos de controle" no passo 4.'
                % (len(bons), ', '.join(bons) or 'nenhum',
                   ('%d ponto(s) de controle ficaram fora da área de interesse: aumente a área para incluí-los.' % fora_roi) if fora_roi else ''))
        n_gcp = escrever_gcp_list(projeto, est_gcp)
        args += ['--gcp', gcp]
    elif os.path.exists(gcp):
        os.replace(gcp, gcp + '.desativado')  # o ODM acharia o arquivo sozinho na pasta

    # RTK (DJI com solução fixa em 90%+ das fotos). O ODM já lê a precisão de cada foto (RtkStd*).
    fotos_meta = list((ler_fotos(projeto) or {}).values())
    rtk = resumo_rtk(fotos_meta) if par.get('usar_rtk', True) else None
    # SIRGAS 2000 nos produtos quando a referência veio de pontos em SIRGAS 2000 ou de RTK (NTRIP da RBMC)
    sirgas_gcp = bool(n_gcp) and (31965 <= int(estado.get('epsg') or 0) <= 31985 or int(estado.get('epsg') or 0) == 4674)
    if par.get('saida_sirgas', True) and fotos_meta and (sirgas_gcp or (rtk and rtk['usar'])):
        lon = statistics.median(v['lon'] for v in fotos_meta)
        lat = statistics.median(v['lat'] for v in fotos_meta)
        zona = int((lon + 180) // 6) + 1
        epsg_sirgas = (31960 + zona) if lat < 0 else (31955 + zona)
        if (31972 <= epsg_sirgas <= 31985) and -75 <= lon <= -28 and -35 <= lat <= 7:
            pos['sirgas_epsg'] = epsg_sirgas
            # só RTK e sem ondulação: as alturas são as elipsoidais do GNSS (com pontos de controle ou N informado
            # a referência vertical é outra e não se declara datum vertical)
            if rtk and rtk['usar'] and not n_gcp and par.get('ondulacao_n') in (None, ''):
                pos['altura_ref'] = 'elipsoidal'
    if rtk and rtk['usar']:
        if n_gcp:
            # Com pontos de controle o ODM descarta o GPS das fotos; com RTK vale usar os dois: as posições
            # das câmeras amarram a geometria do bloco e os pontos de controle, o referencial (o OpenSfM
            # estima um viés entre GPS e modelo, que absorve diferença de referencial vertical).
            args.append('--force-gps')
        elif par.get('ondulacao_n') not in (None, ''):
            # só RTK: altitude elipsoidal das fotos -> ortométrica (H = h - N)
            args += ['--gps-z-offset', '%g' % -float(par['ondulacao_n'])]

    anterior = status_execucao(projeto)
    retomada_de = None
    if retomar:
        if not anterior or anterior.get('estado') not in ('falhou', 'cancelado', 'interrompido') or not anterior.get('etapa'):
            raise ErroUsuario('Não há processamento interrompido para retomar.')
        retomada_de = anterior['etapa']
        if retomada_de not in ('opensfm', 'studio_pos'):  # studio_pos não é etapa do ODM: ver so_pos abaixo
            args += ['--rerun-from', retomada_de]
        # No alinhamento (horas de trabalho) não se força a repetição: cada passo do OpenSfM pula o que já
        # tem resultado em disco, então só o que faltou é refeito. Nas demais etapas, repete a etapa inteira.
    elif os.path.isdir(pasta(projeto, 'opensfm')):
        args.append('--rerun-all')

    pedido = {'args': args, 'app': APP, 'excluir': excluir, 'perfil': par['perfil'],
              'fotos_usadas': usadas, 'fotos_total': roi_info['total'], 'roi': usar_roi, 'gcp': n_gcp,
              'retomada_de': retomada_de, 'path_windows': os.environ.get('STUDIO_PATH_ORIGINAL', SYSTEM32),
              'cfg': cfg_estimativa(projeto, par, usadas), 'pos': pos, 'tarefas_comparacao': TAREFAS_COMPARACAO,
              'so_ajuste': bool(par.get('so_ajuste'))}
    if retomada_de == 'studio_pos':
        # o ODM terminou bem e só os ajustes finais falharam: refaz apenas eles, sem rodar o ODM de novo
        pedido['so_pos'] = True
        pedido['status_anterior'] = anterior
    with open(pasta(projeto, 'studio_execucao.json'), 'w', encoding='utf-8') as f:
        json.dump(pedido, f, ensure_ascii=False, indent=1)
    # o status antigo sai do caminho para a interface não confundir com o novo
    st_path = pasta(projeto, 'studio_status.json')
    if os.path.exists(st_path):
        os.remove(st_path)
    subprocess.run([sys.executable, os.path.join(AQUI, 'executor.py'), '--lancar', pasta(projeto)],
                   creationflags=0x08000000, timeout=30)
    for _ in range(40):  # aguarda o executor se registrar
        if _ler_json(st_path):
            break
        time.sleep(0.25)
    return progresso(projeto)


def cancelar(projeto):
    st = status_execucao(projeto)
    if st and st.get('estado') in ('preparando', 'rodando'):
        open(pasta(projeto, 'studio_cancelar'), 'w').close()  # o executor encerra o ODM em até 1 s
    return progresso(projeto)


_cpu_anterior = [None]
_gpu_cache = {'t': 0, 'v': None}
NVCUDA = os.path.join(SYSTEM32, 'nvcuda.dll')


def uso_gpu():
    """Uso e memória da placa NVIDIA (nvidia-smi), consultado no máximo a cada 3 s."""
    if time.time() - _gpu_cache['t'] < 3:
        return _gpu_cache['v']
    _gpu_cache['t'] = time.time()
    smi = os.path.join(SYSTEM32, 'nvidia-smi.exe')
    if not os.path.exists(smi):
        _gpu_cache['v'] = None
        return None
    try:
        r = subprocess.run([smi, '--query-gpu=name,utilization.gpu,memory.used,memory.total', '--format=csv,noheader,nounits'],
                           capture_output=True, timeout=5, creationflags=0x08000000)
        nome, uso, usada, total = [c.strip() for c in r.stdout.decode('utf-8', 'replace').splitlines()[0].split(',')]
        _gpu_cache['v'] = {'nome': nome, 'uso': float(uso), 'mem_usada_gb': float(usada) / 1024, 'mem_total_gb': float(total) / 1024}
    except Exception:  # noqa: BLE001
        _gpu_cache['v'] = None
    return _gpu_cache['v']


# Tarefas paralelas na comparação de fotos do OpenSfM (o executor aplica só nessa etapa).
# Medido com 412 fotos: 4 threads = 0,4 s/par; 6 ou mais = acima de 2 s/par (a vazão desaba).
TAREFAS_COMPARACAO = 4


# ---------------------------------------------------------------- nitidez das bordas do ortomosaico
#
# O ortomosaico do ODM é desenhado sobre uma malha 2,5D feita da nuvem densa. Dois limites arredondam as bordas
# dos telhados ("derretimento"): (1) a malha tem no máximo --mesh-size vértices (padrão 200 mil) e (2) a nuvem
# densa tem a resolução dos mapas de profundidade, que o ODM define como fração do tamanho da foto (câmeras acima
# de 42 MP têm essa fração cortada pela metade). Teste com o L3 (20 fotos de 100 MP): malha de 1,5 mi de vértices
# deixou a textura reta; a nuvem em "alta" (mapa de 1536 px em vez de 768 px) endireitou a geometria do telhado.
# Os dois são necessários. Medido em 4 processamentos: a nuvem tem ~0,2 ponto por pixel de mapa de profundidade
# (somado em todas as fotos) e a nuvem densa leva ~25 s por megapixel desses mapas.

ESCALA_NUVEM = {'medium': 0.125, 'high': 0.25, 'ultra': 0.5}
QUALIDADES_NUVEM = ['medium', 'high', 'ultra']
ALVO_BORDA_CM = {'alta': 12.0, 'maxima': 8.0}      # lado do pixel do mapa de profundidade no terreno
LIMITE_NUVEM_MIN = {'alta': 90, 'maxima': 240}     # tempo máximo (min) aceito para a nuvem densa ao subir a qualidade
PONTOS_POR_PIXEL_MAPA = 0.2
S_POR_MP_MAPA = 25.0
TETO_VERTICES = {'alta': 2_000_000, 'maxima': 4_000_000}
VERTICES_TESTADOS = 1_600_000  # malhas testadas até 1,5 milhão de vértices (20 fotos de 100 MP)


def px_mapa_profundidade(w, h, qualidade):
    """Largura do mapa de profundidade do ODM (mesma conta de opendm/utils.get_depthmap_resolution)."""
    mp = w * h / 1e6
    mult = 2 if mp < 6 else (0.5 if mp > 42 else 1)
    return min(max(w, h), max(320, int(max(w, h) * ESCALA_NUVEM[qualidade] * mult)))


def plano_bordas(projeto, par, usadas=None, roi_ha=None):
    """O que a opção "Nitidez das bordas" vai pedir ao ODM, com custo e limites. Devolve
    {'args', 'pc_quality', 'mesh_size', 'px_terreno_cm', 'mp_mapa', 'avisos', 'resumo'}."""
    modo = par.get('bordas', 'alta')
    fotos = ler_fotos(projeto) or {}
    base = {'args': [], 'pc_quality': None, 'mesh_size': None, 'px_terreno_cm': None, 'mp_mapa': 0.0, 'avisos': [], 'resumo': ''}
    if not fotos:
        return base
    primeira = next(iter(fotos.values()))
    w, h = primeira['w'], primeira['h']
    gsd = resumo_fotos(projeto).get('gsd_cm') or 5.0
    n = len(usadas) if usadas is not None else len(fotos)
    q0 = 'high' if par.get('perfil') == 'alta' else 'medium'
    dm = lambda q: px_mapa_profundidade(w, h, q)  # noqa: E731
    mp_mapa = lambda q: dm(q) * (dm(q) * h / w) / 1e6  # noqa: E731  (megapixels de um mapa)
    terreno = lambda q: gsd * max(w, h) / dm(q)  # noqa: E731  (lado do pixel do mapa no terreno, cm)
    if not par.get('modelo_3d', True):
        base['args'].append('--skip-3dmodel')
    base['pc_quality'] = q0
    if par.get('perfil') == 'rapido':
        base['resumo'] = 'O perfil Rápido não gera nuvem densa: o ortomosaico sai como no ODM.'
        return base
    base['mp_mapa'], base['px_terreno_cm'] = mp_mapa(q0), terreno(q0)
    if modo == 'padrao':
        base['resumo'] = 'Como o ODM: malha 2,5D de 200 mil vértices e mapas de profundidade de %.0f cm no terreno.' % terreno(q0)
        return base

    # nuvem densa: sobe de qualidade até o alvo, enquanto o tempo previsto for aceitável
    q = q0
    alvo = ALVO_BORDA_CM[modo]
    while terreno(q) > alvo and QUALIDADES_NUVEM.index(q) < len(QUALIDADES_NUVEM) - 1:
        proxima = QUALIDADES_NUVEM[QUALIDADES_NUVEM.index(q) + 1]
        if S_POR_MP_MAPA * n * mp_mapa(proxima) / 60 > LIMITE_NUVEM_MIN[modo]:
            break
        q = proxima
    base.update(pc_quality=q, mp_mapa=mp_mapa(q), px_terreno_cm=terreno(q))
    if q != q0:
        base['args'] += ['--pc-quality', q]
    if terreno(q) > alvo * 1.5:
        base['avisos'].append(
            'A nuvem densa ficou com mapas de %.0f cm no terreno (alvo %.0f cm); subir a qualidade levaria cerca de %.0f h só nessa etapa para %d fotos. '
            'Para bordas mais retas em voos grandes, processe por áreas de interesse menores.'
            % (terreno(q), alvo, S_POR_MP_MAPA * n * mp_mapa(QUALIDADES_NUVEM[min(2, QUALIDADES_NUVEM.index(q) + 1)]) / 3600, n))

    # malha 2,5D: um vértice por ponto esperado da nuvem (até o teto)
    pontos = PONTOS_POR_PIXEL_MAPA * n * mp_mapa(q) * 1e6
    teto = TETO_VERTICES[modo]
    vertices = int(round(min(teto, max(200_000, 0.9 * pontos)), -4))
    base['mesh_size'] = vertices
    base['args'] += ['--mesh-size', str(vertices)]
    if vertices > VERTICES_TESTADOS and n > 100:
        base['avisos'].append('Malha de %.1f milhões de vértices com %d fotos: acima do que foi testado (1,5 milhão, 20 fotos); a texturização usa '
                              'bastante memória. Se faltar memória ou demorar demais, volte para "Padrão" em Nitidez das bordas.' % (vertices / 1e6, n))
    base['resumo'] = ('Malha 2,5D de %.1f milhões de vértices (ODM: 0,2) e nuvem densa em "%s": mapas de profundidade de %.0f cm no terreno (ODM: %.0f cm).'
                      % (vertices / 1e6, {'medium': 'média', 'high': 'alta', 'ultra': 'ultra'}[q], terreno(q), terreno(q0)))
    return base


def cfg_estimativa(projeto, par, fotos_usadas):
    """Dados que a estimativa de tempo usa: tamanho do trabalho e recursos da máquina."""
    fotos = ler_fotos(projeto) or {}
    v = next(iter(fotos.values()), None)
    return {'perfil': par.get('perfil', 'padrao'), 'fotos': fotos_usadas, 'mp': (v['w'] * v['h'] / 1e6) if v else 20,
            'conc': max(1, (os.cpu_count() or 4) - 2), 'gpu': os.path.isfile(NVCUDA),
            'gpu_extracao': bool(par.get('gpu_extracao')), 'dsm': bool(par.get('dsm')), 'dtm': bool(par.get('dtm')),
            'mdt_csf': bool(par.get('dtm') and par.get('mdt_metodo', 'csf') == 'csf'), 'conc_comparacao': TAREFAS_COMPARACAO,
            'modelo_3d': bool(par.get('modelo_3d', True)), 'w': v['w'] if v else None, 'h': v['h'] if v else None,
            'pc_quality': plano_bordas(projeto, par, None).get('pc_quality') if fotos_usadas else None}


def _livre_gb(caminho):
    try:
        return shutil.disk_usage(caminho).free / 2**30
    except OSError:
        return float('inf')  # não medido: não bloqueia nem alerta


def estimativa_projeto(projeto):
    """Tempo previsto com os parâmetros salvos do projeto (passo 4)."""
    import estimativa
    estado = ler_estado(projeto)
    par = estado['parametros']
    if roi_ativa(estado) and par.get('roi_filtrar_fotos'):
        n = len(analisar_roi(projeto, estado['roi'])['dentro'])
    else:
        n = resumo_fotos(projeto).get('total') or 0
    cfg = cfg_estimativa(projeto, par, n)
    e = estimativa.estimar(cfg)
    s = sistema()
    avisos = []
    carga = n * cfg['mp']
    limite = {'rapido': 30000, 'padrao': 16000, 'alta': 7000}[cfg['perfil']] * (s['ram_total_gb'] / 32)
    if carga > limite:
        avisos.append('Para %d fotos de %.0f MP no perfil escolhido, %.0f GB de RAM podem não bastar: considere usar uma área de interesse '
                      'ou o perfil Padrão.' % (n, cfg['mp'], s['ram_total_gb']))
    if not par.get('so_ajuste'):  # a texturização (fora do só-alinhamento) é que cai sem memória virtual
        import memoria
        for a in memoria.avaliar(memoria.instantaneo(), memoria.paginacao_configurada(),
                                 _livre_gb(os.environ.get('SystemDrive', 'C:') + os.sep)):
            avisos.append('%s: %s' % (a['titulo'], a['texto']))
        # a texturização chegou a pedir ~10 GB de memória virtual (714 fotos): sem folga o texrecon cai com "out of memory"
        if s['virtual_livre_gb'] < 15:
            avisos.append('Memória virtual livre agora: %.0f GB de %.0f GB. A texturização pode cair com "out of memory": feche '
                          'programas pesados antes de começar.' % (s['virtual_livre_gb'], s['virtual_total_gb']))
    # só alinhamento: dominado pelas imagens corrigidas (TIFF), ~1,8 MB por MP medido em 1060 fotos de 25 MP (49 GB)
    por_mp = 0.002 if par.get('so_ajuste') else {'rapido': 0.004, 'padrao': 0.012, 'alta': 0.03}[cfg['perfil']]
    disco_gb = carga * por_mp
    livre_gb = _livre_gb(pasta(projeto))  # o disco do projeto, que pode não ser o da pasta padrão
    if disco_gb > livre_gb * 0.8:
        avisos.append('O processamento pode ocupar ~%.0f GB e há %.0f GB livres no disco do projeto.' % (disco_gb, livre_gb))
    fotos_ok = set(analisar_roi(projeto, estado['roi'])['dentro']) if roi_ativa(estado) and par.get('roi_filtrar_fotos') else None
    plano = plano_bordas(projeto, par, fotos_ok, None)
    avisos += plano['avisos']
    return {'total_s': e['total_s'], 'base': e['base'], 'fotos': n, 'mp': cfg['mp'], 'conc': cfg['conc'], 'gpu': cfg['gpu'],
            'bordas': plano['resumo'],
            'etapas': [{'id': k, 'nome': ETAPA_POR_NOME[k][2], 's': v} for k, v in e['etapas'] if v >= 1.5],
            'disco_gb': disco_gb, 'avisos': avisos}


def _ler_texto(caminho):
    """Conteúdo de um arquivo de texto pequeno, sem espaços nas pontas; None se não puder ser lido."""
    try:
        with open(caminho, encoding='utf-8') as f:
            return f.read().strip()
    except OSError:
        return None


def versao_local():
    return _ler_texto(os.path.join(ODM_DIR, 'VERSION')) or '0'


def verificar_maquina():
    """Ficha da máquina para o passo 1: o que atende e o que pode limitar os processamentos."""
    s = sistema()
    itens = []

    def item(nivel, titulo, texto):
        itens.append({'nivel': nivel, 'titulo': titulo, 'texto': texto})

    odm = os.path.isfile(os.path.join(APP, 'run.bat'))
    try:
        versao_odm = open(os.path.join(APP, 'VERSION'), encoding='utf-8').read().strip() if odm else None
    except OSError:
        versao_odm = '?'
    item('ok' if odm else 'erro', 'OpenDroneMap', ('instalado (versão %s)' % versao_odm) if odm else
         'não instalado: feche e abra o Fotogrametria para instalar, ou rode instalar_odm.ps1')
    nucleos = os.cpu_count() or 0
    item('ok' if nucleos >= 8 else 'aviso', 'Processador', '%d threads%s' % (nucleos, '' if nucleos >= 8 else ' — processamentos vão demorar mais'))
    ram = s['ram_total_gb']
    item('ok' if ram >= 30 else ('aviso' if ram >= 15 else 'erro'), 'Memória',
         '%.0f GB%s' % (ram, '' if ram >= 30 else (' — prefira o perfil Padrão e áreas de interesse em voos grandes' if ram >= 15
                                                  else ' — abaixo do mínimo de 16 GB: só voos pequenos')))
    import memoria
    achados = memoria.avaliar(memoria.instantaneo(), memoria.paginacao_configurada(),
                              _livre_gb(os.environ.get('SystemDrive', 'C:') + os.sep))
    if achados:
        for a in achados:
            item(a['nivel'], a['titulo'], a['texto'])
    else:
        item('ok', 'Memória virtual', '%.0f GB (RAM + arquivo de paginação)' % s['virtual_total_gb'])
    gpu = uso_gpu()
    item('ok' if gpu else 'info', 'Placa de vídeo', ('%s, %.0f GB — usada na nuvem de pontos densa' % (gpu['nome'], gpu['mem_total_gb']))
         if gpu else 'sem placa NVIDIA: tudo roda no processador (mais lento na nuvem densa)')
    livre = s['disco_livre_gb']
    item('ok' if livre >= 100 else ('aviso' if livre >= 40 else 'erro'), 'Disco dos projetos',
         '%.0f GB livres em %s%s' % (livre, os.path.splitdrive(PROJETOS)[0] or PROJETOS,
                                     '' if livre >= 100 else ' — um voo de 400 fotos pode ocupar de 30 a 100 GB'))
    if ' ' in PROJETOS:
        item('aviso', 'Pasta dos projetos', 'o caminho tem espaços; algumas ferramentas do ODM podem falhar com isso')
    return {'itens': itens, 'pasta_projetos': PROJETOS, 'odm_instalado': odm}


_atualizacao = {'t': 0, 'v': None}


def checar_atualizacao():
    """Consulta a última Release no GitHub (no máximo a cada 6 h). Repositório privado ou sem
    internet: responde sem aviso, sem erro."""
    if time.time() - _atualizacao['t'] < 6 * 3600 and _atualizacao['v'] is not None:
        return _atualizacao['v']
    repo = _ler_config().get('repositorio') or 'montieur/studio-fotogrametria-instalador'
    local = versao_local()
    r = {'local': local, 'disponivel': False}
    try:
        import requests
        resp = requests.get('https://api.github.com/repos/%s/releases/latest' % repo, timeout=5,
                            headers={'Accept': 'application/vnd.github+json'})
        if resp.status_code == 200:
            d = resp.json()
            remota = (d.get('tag_name') or '').lstrip('v')
            num = lambda v: tuple(int(x) for x in re.findall(r'\d+', v)[:3])  # noqa: E731
            r.update(remota=remota, url=d.get('html_url'), disponivel=bool(remota) and num(remota) > num(local))
        else:
            r['motivo'] = 'GitHub respondeu %d (repositório privado ou sem versões publicadas)' % resp.status_code
    except Exception as e:  # noqa: BLE001 - sem internet, proxy etc.
        r['motivo'] = str(e)[:200]
    _atualizacao.update(t=time.time(), v=r)
    return r


def sistema():
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    ocioso, nucleo, usuario = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
    k.GetSystemTimes(ctypes.byref(ocioso), ctypes.byref(nucleo), ctypes.byref(usuario))
    v = lambda ft: (ft.dwHighDateTime << 32) | ft.dwLowDateTime  # noqa: E731
    atual = (v(ocioso), v(nucleo) + v(usuario))
    cpu = None
    if _cpu_anterior[0]:
        d_ocioso, d_total = atual[0] - _cpu_anterior[0][0], atual[1] - _cpu_anterior[0][1]
        if d_total > 0:
            cpu = max(0.0, min(100.0, 100.0 * (1 - d_ocioso / d_total)))
    _cpu_anterior[0] = atual

    import memoria
    mem = memoria.instantaneo() or {'ram_total_gb': 0.0, 'ram_livre_gb': 0.0, 'virtual_total_gb': 0.0, 'virtual_livre_gb': 0.0}
    disco = shutil.disk_usage(PROJETOS)
    return {'cpu': cpu, 'gpu': uso_gpu(), 'ram_usada_gb': mem['ram_total_gb'] - mem['ram_livre_gb'], 'ram_total_gb': mem['ram_total_gb'],
            # memória "comprometível" livre (RAM + arquivo de paginação): quando acaba, programas caem mesmo com RAM sobrando
            'virtual_livre_gb': mem['virtual_livre_gb'], 'virtual_total_gb': mem['virtual_total_gb'],
            'disco_livre_gb': disco.free / 2**30, 'disco_total_gb': disco.total / 2**30}


_CARACTERES_LOGOTIPO = set('MNdhmyso+/:.`-\\ ')


def eh_logotipo(linha):
    """Linha do desenho em caracteres que o ODM imprime ao terminar (só M, N e símbolos, ≥ 30 colunas)."""
    texto = linha.split(']', 1)[-1].strip() if linha.startswith('[') else linha.strip()
    return len(texto) >= 30 and set(texto) <= _CARACTERES_LOGOTIPO and sum(c in 'MN' for c in texto) >= 10


def _ler_cauda(caminho, linhas):
    """Últimas linhas do registro para a tela. O desenho final do ODM não é mostrado (o arquivo
    processamento.log continua íntegro)."""
    if not os.path.exists(caminho):
        return []
    with open(caminho, 'rb') as f:
        f.seek(0, 2)
        tam = f.tell()
        f.seek(max(0, tam - 200 * (linhas + 60)))  # folga: as ~55 linhas do desenho saem da contagem
        texto = f.read().decode('utf-8', 'replace')
    return [l for l in texto.splitlines() if not eh_logotipo(l)][-linhas:]


def eta_status(projeto, st):
    """Previsão ao vivo de um processamento. Processamentos iniciados antes da estimativa
    existir não têm 'cfg' no status: ela é reconstruída a partir dos argumentos do ODM."""
    import estimativa
    cfg = st.get('cfg')
    if not cfg:
        args = st.get('args') or []
        par = {'perfil': st.get('perfil') or 'padrao', 'dsm': '--dsm' in args, 'dtm': '--dtm' in args,
               'gpu_extracao': 'sift' in args}
        cfg = cfg_estimativa(projeto, par, st.get('fotos_usadas') or resumo_fotos(projeto).get('total') or 0)
    try:
        return estimativa.ao_vivo(cfg, st)
    except Exception:  # noqa: BLE001 - a estimativa nunca deve derrubar o acompanhamento
        return None


def progresso(projeto):
    st = status_execucao(projeto)
    historico = _ler_json(pasta(projeto, 'studio_historico.json'), []) or []
    base = {'sistema': sistema(), 'historico': list(reversed(historico[-10:])),
            'etapas_lista': [{'id': e[0], 'nome': e[2]} for e in ETAPAS]}
    if not st:
        return dict(base, estado='nenhum', log=_ler_cauda(pasta(projeto, 'processamento.log'), 60))
    agora = time.time()
    ativo = st['estado'] in ('preparando', 'rodando')
    atual = st.get('etapa')
    vistas = st.get('etapas', {})
    idx_atual = next((i for i, e in enumerate(ETAPAS) if e[0] == atual), -1)
    etapas = []
    for i, (eid, _, nome) in enumerate(ETAPAS):
        info = vistas.get(eid)
        if info:
            fim = info.get('fim')
            if eid == atual and st['estado'] != 'concluido':
                situacao = 'atual' if ativo else st['estado']
            else:
                situacao = 'feita'
            dur = (fim or (agora if ativo else st.get('fim') or agora)) - info['inicio']
            etapas.append({'id': eid, 'nome': nome, 'situacao': situacao, 'inicio': info['inicio'], 'duracao': dur})
        else:
            if st.get('retomada_de') and i < next((j for j, e in enumerate(ETAPAS) if e[0] == st['retomada_de']), 0):
                situacao = 'anterior'  # feita num processamento anterior
            else:
                situacao = 'pulada' if (i < idx_atual or st['estado'] == 'concluido') else 'pendente'
            etapas.append({'id': eid, 'nome': nome, 'situacao': situacao, 'inicio': None, 'duracao': None})
    eta = eta_status(projeto, st)
    if eta:
        for e in etapas:
            e['previsto'] = eta['previsto'].get(e['id'])
    pct = _pct(st, eta)
    nome_atual = ETAPA_POR_NOME[atual][2] if atual in ETAPA_POR_NOME else 'Preparando'
    return dict(base, estado=st['estado'], ativo=ativo, etapa=atual, etapa_nome=nome_atual, pct=pct,
                restante_s=eta['restante_s'] if eta and ativo else None, termino=eta['termino'] if eta and ativo else None,
                correcao=eta['correcao'] if eta else None,
                inicio=st['inicio'], decorrido=(st.get('fim') or agora) - st['inicio'] if not ativo else agora - st['inicio'],
                codigo=st.get('codigo'), etapas=etapas, ultima_linha=st.get('ultima_linha', ''),
                perfil=st.get('perfil'), fotos_usadas=st.get('fotos_usadas'), fotos_total=st.get('fotos_total'),
                roi=st.get('roi'), gcp=st.get('gcp'), retomada_de=st.get('retomada_de'),
                pode_retomar=st['estado'] in ('falhou', 'cancelado', 'interrompido') and bool(atual),
                alertas=verificar_produtos(projeto) if st['estado'] == 'concluido' and os.path.exists(pasta(projeto, 'odm_orthophoto', 'odm_orthophoto.tif')) else [],
                cancelando=os.path.exists(pasta(projeto, 'studio_cancelar')),
                log=_ler_cauda(pasta(projeto, 'processamento.log'), 200))


def processamentos():
    """Resumo de todos os projetos com processamento ativo ou recém-terminado (cabeçalho e bandeja)."""
    saida = []
    for nome in nomes_projetos():
        if not disponivel(nome):
            continue
        st = status_execucao(nome)
        if not st:
            continue
        atual = st.get('etapa')
        ativo = st['estado'] in ('preparando', 'rodando')
        eta = eta_status(nome, st) if ativo else None
        saida.append({'projeto': nome, 'estado': st['estado'], 'fim': st.get('fim'), 'inicio': st.get('inicio'),
                      'etapa_nome': ETAPA_POR_NOME[atual][2] if atual in ETAPA_POR_NOME else 'Preparando',
                      'pct': _pct(st, eta), 'restante_s': eta['restante_s'] if eta else None,
                      'termino': eta['termino'] if eta else None})
    return saida


def _pct(st, eta):
    """Progresso em %: pelo tempo (gasto / gasto + restante previsto) quando há estimativa."""
    if st['estado'] == 'concluido':
        return 100
    atual = st.get('etapa')
    por_etapa = ETAPA_POR_NOME[atual][1] if atual in ETAPA_POR_NOME else 0
    if eta and st['estado'] in ('preparando', 'rodando') and eta['restante_s']:
        gasto = time.time() - st['inicio']
        return max(por_etapa, min(99, int(100 * gasto / (gasto + eta['restante_s']))))
    return por_etapa


def recuperar_ao_iniciar():
    """Ao ligar a interface: fecha status de processamentos que morreram com o PC desligado
    (status_execucao corrige o status) e devolve fotos que ficaram separadas pela ROI."""
    for nome in nomes_projetos():
        if disponivel(nome) and not rodando(nome):
            _restaurar_fotos(nome)


# ---------------------------------------------------------------- resultados e checagem

def _tamanho(caminho):
    if os.path.isdir(caminho):
        return sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(caminho) for f in fs)
    return os.path.getsize(caminho)


def resultados(projeto):
    import rasterio
    from rasterio.warp import transform_bounds
    estado = ler_estado(projeto)
    produtos = []
    for nome, rel in PRODUTOS:
        c = pasta(projeto, *rel.split('/'))
        if os.path.exists(c):
            produtos.append({'nome': nome, 'caminho': rel, 'mb': round(_tamanho(c) / 1048576, 1)})
    orto = pasta(projeto, 'odm_orthophoto', 'odm_orthophoto.tif')
    limites = None
    gsd = None
    if os.path.exists(orto):
        with rasterio.open(orto) as ds:
            b = transform_bounds(ds.crs, 'EPSG:4326', *ds.bounds)
            limites = [[b[1], b[0]], [b[3], b[2]]]
            gsd = abs(ds.transform.a) * 100
            crs = ds.crs.to_string()
    estat = None
    st = pasta(projeto, 'opensfm', 'stats', 'stats.json')
    if os.path.exists(st):
        with open(st, encoding='utf-8') as f:
            dados = json.load(f)
        g = dados.get('gcp_errors') or {}
        r = dados.get('reconstruction_statistics') or {}
        estat = {
            'gcp_erro_medio': g.get('average_error'), 'gcp_ce90': g.get('ce90'), 'gcp_le90': g.get('le90'),
            'fotos_alinhadas': r.get('reconstructed_shots_count'), 'fotos_total': r.get('initial_shots_count'),
            'erro_reprojecao': (dados.get('reprojection_errors') or {}).get('normalized') if isinstance(dados.get('reprojection_errors'), dict) else None,
        }
    return {
        'produtos': produtos, 'limites': limites, 'gsd_cm': gsd, 'crs': crs if limites else None,
        'zoom_nativo': (round(math.log2(156543.034 * math.cos(math.radians((limites[0][0] + limites[1][0]) / 2)) / (gsd / 100)))
                        if limites and gsd else None),
        'pontos': estado['pontos'], 'checagem': estado['checagem'], 'estat': estat,
        'resumo_checagem': resumo_checagem(estado), 'alertas': verificar_produtos(projeto) if limites else [],
    }


_verif_cache = {}


def alertas_residuos_gcp(projeto):
    """Pontos de controle muito longe de onde o modelo ajustado os coloca. Um ponto destoante
    costuma ser coordenada de outro lugar (croqui, ponto trocado) ou alvo marcado errado,
    e puxa o georreferenciamento de todos os produtos."""
    gj = _ler_json(pasta(projeto, 'odm_georeferencing', 'ground_control_points.geojson'), {}) or {}
    erros = {}
    for f in gj.get('features') or []:
        p = f.get('properties') or {}
        e = p.get('error')
        if p.get('id') and isinstance(e, list) and len(e) == 3:
            erros[p['id']] = (math.hypot(e[0], e[1]), abs(e[2]))
    if len(erros) < 3:
        return []
    tot = {k: math.hypot(h, v) for k, (h, v) in erros.items()}
    mediana = sorted(tot.values())[len(tot) // 2]
    ruins = sorted((k for k, t in tot.items() if t > 0.30 and t > 4 * max(mediana, 0.03)), key=lambda k: -tot[k])
    saida = []
    for k in ruins:
        outros = max(t for n, t in tot.items() if n not in ruins)
        m = lambda x: ('%.2f m' % x).replace('.', ',')  # noqa: E731
        saida.append('O ponto de controle %s ficou a %s de onde o modelo o coloca (horizontal %s, vertical %s); '
                     'os outros ficaram a até %s. Confira a coordenada e o croqui desse ponto e a marcação nas fotos. '
                     'Se não encontrar o erro, mude o papel dele para "checagem" ou "ignorar" no passo 3 e processe de novo.'
                     % (k, m(tot[k]), m(erros[k][0]), m(erros[k][1]), m(outros)))
    return saida


def verificar_produtos(projeto):
    """Confere os produtos depois do processamento e devolve alertas em linguagem simples.
    O ODM pode 'concluir' com resultados inúteis (ex.: georreferenciamento com 1 ponto de controle)."""
    import rasterio
    orto = pasta(projeto, 'odm_orthophoto', 'odm_orthophoto.tif')
    stats_p = pasta(projeto, 'opensfm', 'stats', 'stats.json')
    chave = tuple(os.path.getmtime(c) if os.path.exists(c) else 0 for c in (orto, stats_p))
    if _verif_cache.get(projeto, (None,))[0] == chave:
        return _verif_cache[projeto][1]
    alertas = []
    if os.path.exists(orto):
        with rasterio.open(orto) as ds:
            f = max(1, max(ds.width, ds.height) / 1200)
            m = ds.read_masks(1, out_shape=(max(1, int(ds.height / f)), max(1, int(ds.width / f))))
        validos = float((m > 0).mean() * 100)
        if validos < 5:
            alertas.append('O ortomosaico está praticamente vazio (%.1f%% da área com imagem). O resultado não é utilizável.' % validos)
        elif validos < 40:
            alertas.append('Só %.0f%% do retângulo do ortomosaico tem imagem. Confira a área de interesse e a cobertura do voo.' % validos)
    st = _ler_json(stats_p, {}) or {}
    rec = st.get('reconstruction_statistics') or {}
    if rec.get('initial_shots_count') and rec.get('reconstructed_shots_count') is not None:
        perdidas = rec['initial_shots_count'] - rec['reconstructed_shots_count']
        if perdidas > max(2, 0.1 * rec['initial_shots_count']):
            alertas.append('%d de %d fotos não foram alinhadas. Pode haver buracos no ortomosaico.' % (perdidas, rec['initial_shots_count']))
        if (rec.get('components') or 1) > 1:
            alertas.append('As fotos formaram %d blocos separados: os produtos podem ter partes desencontradas.' % rec['components'])
    gps = (st.get('gps_errors') or {}).get('average_error')
    usou_gcp = os.path.exists(pasta(projeto, 'gcp_list.txt'))
    if gps is not None and usou_gcp and gps > 30:
        alertas.append('O modelo ficou a %.0f m, em média, das posições GPS das fotos. Com pontos de controle isso indica '
                       'georreferenciamento errado (poucos pontos, ponto marcado no alvo errado ou coordenada trocada).' % gps)
    if usou_gcp:
        with open(pasta(projeto, 'gcp_list.txt'), encoding='utf-8') as fh:
            nomes = {l.split()[6] for l in fh.read().splitlines()[1:] if len(l.split()) > 6}
        if 0 < len(nomes) < 3:
            alertas.append('Só %d ponto(s) de controle foram usados (%s). Com menos de 3 o ODM não consegue ajustar escala e rotação.'
                           % (len(nomes), ', '.join(sorted(nomes))))
        alertas += alertas_residuos_gcp(projeto)
    _verif_cache[projeto] = (chave, alertas)
    return alertas


def preview_orto(projeto):
    import numpy as np
    import rasterio
    orto = pasta(projeto, 'odm_orthophoto', 'odm_orthophoto.tif')
    cache = pasta(projeto, 'studio_preview.png')
    if os.path.exists(cache) and os.path.getmtime(cache) >= os.path.getmtime(orto):
        with open(cache, 'rb') as f:
            return f.read()
    with rasterio.open(orto) as ds:
        fator = max(ds.width, ds.height) / 2400
        alt, larg = int(ds.height / fator), int(ds.width / fator)
        bandas = ds.read(out_shape=(ds.count, alt, larg))
    rgb = np.moveaxis(bandas[:3], 0, -1)
    if bandas.shape[0] >= 4:
        alfa = bandas[3]
    else:
        alfa = np.where(rgb.sum(axis=2) > 0, 255, 0).astype('uint8')
    im = Image.fromarray(np.dstack([rgb, alfa]).astype('uint8'), 'RGBA')
    im.save(cache, 'PNG', optimize=True)
    with open(cache, 'rb') as f:
        return f.read()


_TILE_VAZIO = None
_limites_orto = {}  # caminho -> (mtime, limites em EPSG:3857)


def tile_orto(projeto, z, x, y):
    """Tile XYZ (256 px, Web Mercator) do ortomosaico em resolução total, para o mapa da interface."""
    global _TILE_VAZIO
    import numpy as np
    import rasterio
    from rasterio.transform import from_bounds as tr_from_bounds
    from rasterio.warp import Resampling, reproject, transform_bounds
    if _TILE_VAZIO is None:
        buf = io.BytesIO()
        Image.new('RGBA', (256, 256), (0, 0, 0, 0)).save(buf, 'PNG')
        _TILE_VAZIO = buf.getvalue()
    orto = pasta(projeto, 'odm_orthophoto', 'odm_orthophoto.tif')
    if not os.path.exists(orto):
        return _TILE_VAZIO
    meio = 20037508.342789244
    res = 2 * meio / 2 ** z
    minx, maxy = -meio + x * res, meio - y * res
    maxx, miny = minx + res, maxy - res
    mt = os.path.getmtime(orto)
    if _limites_orto.get(orto, (None,))[0] != mt:
        with rasterio.open(orto) as ds:
            _limites_orto[orto] = (mt, transform_bounds(ds.crs, 'EPSG:3857', *ds.bounds))
    b = _limites_orto[orto][1]
    if maxx < b[0] or minx > b[2] or maxy < b[1] or miny > b[3]:
        return _TILE_VAZIO
    with rasterio.open(orto) as ds:
        n = min(ds.count, 4)
        destino = np.zeros((n, 256, 256), dtype=np.uint8)
        reproject(source=rasterio.band(ds, list(range(1, n + 1))), destination=destino,
                  dst_transform=tr_from_bounds(minx, miny, maxx, maxy, 256, 256), dst_crs='EPSG:3857',
                  resampling=Resampling.bilinear)
    if n < 4:
        alfa = np.where(destino[:3].sum(axis=0) > 0, 255, 0).astype(np.uint8)
        destino = np.concatenate([destino[:3], alfa[None]], axis=0)
    buf = io.BytesIO()
    Image.fromarray(np.moveaxis(destino, 0, -1), 'RGBA').save(buf, 'PNG')
    return buf.getvalue()


def _abrir_raster_ponto(projeto, nome_ponto):
    estado = ler_estado(projeto)
    ponto = next((p for p in estado['pontos'] if p['nome'] == nome_ponto), None)
    if not ponto:
        raise ErroUsuario('Ponto não encontrado.')
    return estado, ponto


def recorte_orto(projeto, nome_ponto, lado_m, saida):
    import numpy as np
    import rasterio
    from rasterio.windows import from_bounds
    _, ponto = _abrir_raster_ponto(projeto, nome_ponto)
    orto = pasta(projeto, 'odm_orthophoto', 'odm_orthophoto.tif')
    with rasterio.open(orto) as ds:
        tr = Transformer.from_crs('EPSG:4326', ds.crs, always_xy=True)
        x, y = tr.transform(ponto['lon'], ponto['lat'])
        h = lado_m / 2
        janela = from_bounds(x - h, y - h, x + h, y + h, ds.transform)
        dados = ds.read([1, 2, 3], window=janela, out_shape=(3, saida, saida), boundless=True, fill_value=0)
    im = Image.fromarray(np.moveaxis(dados, 0, -1).astype('uint8'), 'RGB')
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=90)
    return buf.getvalue()


def registrar_checagem(projeto, nome_ponto, u, v, lado_m, saida):
    import rasterio
    estado, ponto = _abrir_raster_ponto(projeto, nome_ponto)
    orto = pasta(projeto, 'odm_orthophoto', 'odm_orthophoto.tif')
    with rasterio.open(orto) as ds:
        crs = ds.crs
    tr = Transformer.from_crs('EPSG:4326', crs, always_xy=True)
    volta = Transformer.from_crs(crs, 'EPSG:%d' % estado['epsg'], always_xy=True)
    x0, y0 = tr.transform(ponto['lon'], ponto['lat'])
    x = x0 - lado_m / 2 + float(u) * lado_m / saida
    y = y0 + lado_m / 2 - float(v) * lado_m / saida
    E, N = volta.transform(x, y)
    dz = None
    dsm = pasta(projeto, 'odm_dem', 'dsm.tif')
    if os.path.exists(dsm):
        with rasterio.open(dsm) as dd:
            tz = Transformer.from_crs(crs, dd.crs, always_xy=True)
            xz, yz = tz.transform(x, y)
            z = next(dd.sample([(xz, yz)]))[0]
            if dd.nodata is None or z != dd.nodata:
                dz = float(z) - ponto['H']
    with trava(projeto):
        estado = ler_estado(projeto)
        estado['checagem'][nome_ponto] = {'E': E, 'N': N, 'dE': E - ponto['E'], 'dN': N - ponto['N'], 'dH': dz}
        salvar_estado(projeto, estado)
    return {'checagem': estado['checagem'], 'resumo_checagem': resumo_checagem(estado)}


def resumo_checagem(estado):
    vals = list(estado['checagem'].values())
    if not vals:
        return None
    rmse = lambda xs: math.sqrt(sum(x * x for x in xs) / len(xs)) if xs else None  # noqa: E731
    dE = [v['dE'] for v in vals]
    dN = [v['dN'] for v in vals]
    dH = [v['dH'] for v in vals if v['dH'] is not None]
    rE, rN = rmse(dE), rmse(dN)
    return {'n': len(vals), 'rmse_E': rE, 'rmse_N': rN, 'rmse_H': rmse(dH),
            'rmse_planimetrico': math.hypot(rE, rN)}


# ---------------------------------------------------------------- relatório STUDIO (PDF)

def contexto_relatorio(projeto):
    import rasterio
    estado = anotar_pontos(projeto, ler_estado(projeto))
    fotos = ler_fotos(projeto) or {}
    resumo = resumo_fotos(projeto)
    st = status_execucao(projeto) or {}
    orto = pasta(projeto, 'odm_orthophoto', 'odm_orthophoto.tif')
    crs_mapa, area_orto = None, None
    if os.path.exists(orto):
        with rasterio.open(orto) as ds:
            crs_mapa = ds.crs.to_string()
            f = max(1, max(ds.width, ds.height) / 1500)
            m = ds.read_masks(1, out_shape=(int(ds.height / f), int(ds.width / f)))
            area_orto = float((m > 0).sum()) * abs(ds.transform.a * f) * abs(ds.transform.e * f) / 10000
    elif fotos:
        v = next(iter(fotos.values()))
        crs_mapa = 'EPSG:%d' % _utm_local(v['lat'], v['lon'])
    tr_local = Transformer.from_crs('EPSG:4326', crs_mapa, always_xy=True) if crs_mapa else None
    usadas = None
    if st.get('roi') and estado.get('roi'):
        usadas = set(analisar_roi(projeto, estado['roi'])['dentro']) if st.get('fotos_usadas') != st.get('fotos_total') else None
    pegadas = []
    if tr_local and fotos:
        # pegada calculada em UTM local e levada ao CRS do mapa
        v0 = next(iter(fotos.values()))
        epsg_utm = 'EPSG:%d' % _utm_local(v0['lat'], v0['lon'])
        utm = Transformer.from_crs('EPSG:4326', epsg_utm, always_xy=True)
        de_utm = Transformer.from_crs(epsg_utm, crs_mapa, always_xy=True)
        for n, cam in fotos.items():
            if usadas is not None and n not in usadas:
                continue
            g = _pegada(cam, utm)
            pegadas.append([de_utm.transform(x, y) for x, y in g.exterior.coords])
    roi = estado.get('roi') if st.get('roi') or roi_ativa(estado) else None
    overlap_odm = pasta(projeto, 'opensfm', 'stats', 'overlap.png')
    try:
        versao = open(os.path.join(APP, 'VERSION'), encoding='utf-8').read().strip()
    except OSError:
        versao = ''
    s = sistema()
    res_dem = {}
    for nome in ('dsm', 'dtm'):
        c = pasta(projeto, 'odm_dem', '%s.tif' % nome)
        if os.path.exists(c):
            with rasterio.open(c) as ds:
                res_dem[nome] = abs(ds.transform.a) * 100
    args = st.get('args') or []
    def arg(nome):
        return args[args.index(nome) + 1] if nome in args and args.index(nome) + 1 < len(args) else None
    terreno = TERRENOS.get(estado['parametros'].get('terreno'), {}).get('nome', 'personalizado')
    classificacao = ('SMRF — %s (janela %s m, declividade %s, limiar %s m)%s' % (
        terreno, arg('--smrf-window'), arg('--smrf-slope'), arg('--smrf-threshold'),
        ' + retificação do solo' if '--pc-rectify' in args else '')) if '--pc-classify' in args or '--dtm' in args else 'não classificada'
    if os.path.exists(pasta(projeto, 'odm_dem', 'dtm_odm.tif')):
        csf = (TERRENOS.get(estado['parametros'].get('terreno')) or TERRENOS['urbano'])['csf']
        classificacao = 'CSF (simulação de tecido) — %s (tecido %g m, rigidez %d); MDT do ODM (SMRF) guardado como dtm_odm.tif' % (
            terreno, csf['resolution'], csf['rigidness'])
    import precisao as pr
    prec = _ler_json(pasta(projeto, pr.ARQUIVO), None)
    if prec and prec.get('chave') != pr.chave(pasta(projeto), ler_estado(projeto)):
        prec = None  # desatualizada: pontos ou marcações mudaram depois do cálculo
    return {
        'precisao': prec,
        'res_dem': res_dem, 'classificacao': classificacao,
        'projeto': projeto, 'estado': estado, 'status': st, 'versao_odm': versao,
        'voo': _resumo_voo(resumo),
        'centros': resumo.get('centros') or [], 'fotos_usadas_set': usadas, 'pegadas': pegadas,
        'roi': roi, 'roi_xy': [tr_local.transform(lon, lat) for lat, lon in roi] if roi and tr_local else None,
        'roi_ha': analisar_roi(projeto, roi)['area_ha'] if roi else None,
        'crs_mapa': crs_mapa, 'orto': orto if os.path.exists(orto) else None, 'area_orto_ha': area_orto,
        'dsm': pasta(projeto, 'odm_dem', 'dsm.tif') if os.path.exists(pasta(projeto, 'odm_dem', 'dsm.tif')) else None,
        'dtm': pasta(projeto, 'odm_dem', 'dtm.tif') if os.path.exists(pasta(projeto, 'odm_dem', 'dtm.tif')) else None,
        'resultados': resultados(projeto) if os.path.exists(orto) else None,
        'resumo_checagem': resumo_checagem(estado),
        'historico': _ler_json(pasta(projeto, 'studio_historico.json'), []) or [],
        'overlap_odm': overlap_odm if os.path.exists(overlap_odm) else None,
        'relatorio_odm': pasta(projeto, 'odm_report', 'report.pdf') if os.path.exists(pasta(projeto, 'odm_report', 'report.pdf')) else None,
        'computador': '%d threads lógicas · %.0f GB de RAM · ODM nativo para Windows (sem máquina virtual)' % (os.cpu_count() or 0, s['ram_total_gb']),
    }


def _resumo_voo(resumo):
    """Data, horários e duração do voo a partir do EXIF (formato 'AAAA:MM:DD HH:MM:SS')."""
    from datetime import datetime
    def ler(t):
        try:
            return datetime.strptime(t, '%Y:%m:%d %H:%M:%S')
        except (TypeError, ValueError):
            return None
    ini, fim = ler(resumo.get('inicio')), ler(resumo.get('fim'))
    return {
        'data': ini.strftime('%d/%m/%Y') if ini else '—',
        'hora_inicio': ini.strftime('%H:%M') if ini else '—',
        'hora_fim': fim.strftime('%H:%M') if fim else '—',
        'duracao_s': (fim - ini).total_seconds() if ini and fim else None,
        'camera': resumo.get('camera'), 'resolucao': resumo.get('resolucao'),
        'total': resumo.get('total'), 'com_gps': resumo.get('com_gps'), 'obliquas': resumo.get('obliquas'),
        'altura': resumo.get('altura_mediana'), 'altura_min': resumo.get('altura_min'), 'altura_max': resumo.get('altura_max'),
        'gsd': resumo.get('gsd_cm'),
    }


# ---------------------------------------------------------------- precisão (ET-CQDG)

def precisao(projeto, calcular=False):
    """Análise de precisão pelos pontos triangulados no ajuste (precisao.py, em processo separado: lê a
    reconstrução inteira). Devolve o último cálculo e se ele ainda vale para os pontos/marcações atuais."""
    import precisao as pr
    rec = pasta(projeto, 'opensfm', 'reconstruction.topocentric.json')
    if not os.path.exists(rec):
        return {'disponivel': False}
    estado = ler_estado(projeto)
    t = trabalho(projeto)
    atual = _ler_json(pasta(projeto, pr.ARQUIVO), None)
    valido = bool(atual and atual.get('chave') == pr.chave(pasta(projeto), estado))
    rodando = bool(t.get('precisao') and t['precisao'].poll() is None)
    if calcular and not rodando and not valido:
        binodm = os.path.join(APP, 'SuperBuild', 'install', 'bin')  # DLLs das extensões do OpenSfM
        env = dict(os.environ, PROJ_LIB=os.path.join(binodm, 'data', 'proj'), PROJ_DATA=os.path.join(binodm, 'data', 'proj'),
                   PATH=binodm + os.pathsep + os.environ.get('PATH', ''))
        t['precisao'] = subprocess.Popen([sys.executable, os.path.join(AQUI, 'precisao.py'), pasta(projeto)], env=env,
                                         creationflags=0x08000000, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        rodando = True
    erro = None
    if t.get('precisao') and t['precisao'].poll() not in (None, 0):
        erro = t['precisao'].stderr.read().decode('utf-8', 'replace')[-400:] if t['precisao'].stderr else 'falhou'
    return {'disponivel': True, 'valido': valido, 'rodando': rodando, 'erro': erro, 'resultado': atual}


def _epsg_orto_projetado_em_metros(crs):
    """Retorna o EPSG que realmente define a grade da ortofoto, se for métrico."""
    if crs is None or not crs.is_projected:
        return None
    try:
        epsg = crs.to_epsg()
        fator_unidade = crs.linear_units_factor[1]
    except (AttributeError, TypeError, ValueError):
        return None
    if epsg is None or not math.isclose(float(fator_unidade), 1.0, rel_tol=0.0, abs_tol=1e-9):
        return None
    return int(epsg)


def true_ortho(projeto, acao=None, modo_vegetacao='padrao', fachada_transparente=False):
    """Gera True Ortho geométrica ou uma saída híbrida que reutiliza textura ODM nas copas altas."""
    import true_ortho as to
    if modo_vegetacao not in ('padrao', 'hibrido'):
        return {'disponivel': True, 'rodando': False, 'erro': 'Modo de vegetação inválido.', 'status': None}
    base = pasta(projeto)
    if not os.path.exists(pasta(projeto, 'opensfm', 'reconstruction.topocentric.json')) or \
            not os.path.exists(pasta(projeto, 'odm_orthophoto', 'odm_orthophoto.tif')):
        return {'disponivel': False}
    t = trabalho(projeto)
    proc = t.get('trueortho')
    rodando = bool(proc and proc.poll() is None)
    modo_rodando = t.get('trueortho_modo', 'padrao')
    if acao == 'cancelar' and rodando:
        sufixo = '_hibrida' if modo_rodando == 'hibrido' else ''
        open(os.path.join(base, to.ARQ_CANCELAR + sufixo), 'w').close()
    if acao == 'iniciar' and not rodando:
        if (status_execucao(projeto) or {}).get('estado') in ('preparando', 'rodando'):
            return {'disponivel': True, 'rodando': False, 'erro': 'Espere o processamento do projeto terminar.', 'status': None}
        try:
            import rasterio
            with rasterio.open(pasta(projeto, 'odm_orthophoto', 'odm_orthophoto.tif')) as orto:
                epsg = _epsg_orto_projetado_em_metros(orto.crs)
        except Exception as e:  # falha de leitura da própria grade de entrada
            return {'disponivel': True, 'rodando': False,
                    'erro': 'Não foi possível ler o CRS da ortofoto: %s' % e, 'status': None}
        if not epsg:
            return {'disponivel': True, 'rodando': False,
                    'erro': 'A ortofoto precisa declarar um EPSG projetado em metros.', 'status': None}
        binodm = os.path.join(APP, 'SuperBuild', 'install', 'bin')
        env = dict(os.environ, PROJ_LIB=os.path.join(binodm, 'data', 'proj'), PROJ_DATA=os.path.join(binodm, 'data', 'proj'),
                   PATH=binodm + os.pathsep + os.environ.get('PATH', ''))
        sufixo = '_hibrida' if modo_vegetacao == 'hibrido' else ''
        arquivo_status = to.ARQ_STATUS.replace('.json', sufixo + '.json')
        arquivo_cancelar = to.ARQ_CANCELAR + sufixo
        for f in (arquivo_status, arquivo_cancelar):
            try:
                os.remove(os.path.join(base, f))
            except OSError:
                pass
        t['trueortho_modo'] = modo_vegetacao
        t['trueortho'] = subprocess.Popen([sys.executable, os.path.join(AQUI, 'true_ortho.py'), base, str(epsg),
                                           '3', '1', '-', '-', modo_vegetacao] +
                                          (['fachada'] if fachada_transparente else []), env=env,
                                          creationflags=0x08000000, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        proc = t['trueortho']
        rodando = True
    modo_status = modo_rodando if rodando else modo_vegetacao
    sufixo_status = '_hibrida' if modo_status == 'hibrido' else ''
    arquivo_status = to.ARQ_STATUS.replace('.json', sufixo_status + '.json')
    status = _ler_json(os.path.join(base, arquivo_status), None)
    erro = None
    if proc and not rodando and modo_rodando == modo_status and proc.poll() not in (None, 0):
        erro = proc.stderr.read().decode('utf-8', 'replace')[-400:] if proc.stderr else 'falhou'
    elif status and status.get('estado') in ('preparando', 'rodando') and not rodando:
        erro = 'O processo terminou sem concluir (interrompido). Gere de novo.'  # morreu junto com o servidor, por exemplo
    pasta_saida = 'true_ortho_hibrida' if modo_status == 'hibrido' else 'true_ortho'
    return {'disponivel': True, 'rodando': rodando, 'erro': erro, 'status': status,
            'modoVegetacao': modo_status, 'produto': pasta_saida + '/true_ortho.tif',
            'existe': os.path.exists(pasta(projeto, pasta_saida, 'true_ortho.tif'))}


def gerar_relatorio(projeto):
    t = trabalho(projeto)
    if t.get('relatorio', {}).get('rodando'):
        return t['relatorio']
    t['relatorio'] = {'rodando': True, 'erro': None, 'arquivo': None, 'inicio': time.time()}

    def rodar():
        try:
            import relatorio
            ctx = contexto_relatorio(projeto)
            caminho = relatorio.gerar(ctx, pasta(projeto, 'relatorio_studio'), os.path.join(WEB, 'logo.png'))
            t['relatorio']['arquivo'] = os.path.relpath(caminho, pasta(projeto)).replace(os.sep, '/')
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            t['relatorio']['erro'] = '%s: %s' % (type(e).__name__, e)
        t['relatorio']['rodando'] = False

    threading.Thread(target=rodar, daemon=True).start()
    return t['relatorio']


def situacao_relatorio(projeto):
    t = trabalho(projeto).get('relatorio')
    existente = None
    d = pasta(projeto, 'relatorio_studio')
    if os.path.isdir(d):
        pdfs = [f for f in os.listdir(d) if f.lower().endswith('.pdf')]
        if pdfs:
            existente = {'arquivo': 'relatorio_studio/' + pdfs[0], 'data': os.path.getmtime(os.path.join(d, pdfs[0]))}
    return {'trabalho': t, 'existente': existente}


def contexto_checagem(projeto):
    """Dados do relatório de pontos de checagem: só vale com a análise de precisão em dia."""
    import precisao as pr
    estado = anotar_pontos(projeto, ler_estado(projeto))
    prec = _ler_json(pasta(projeto, pr.ARQUIVO), None)
    if not prec or prec.get('chave') != pr.chave(pasta(projeto), ler_estado(projeto)):
        raise ErroUsuario('Calcule a análise de precisão antes de gerar o relatório de checagem.')
    if not prec.get('checagem'):
        raise ErroUsuario('Não há pontos de checagem com marcações suficientes (marque cada ponto em pelo menos 2 fotos).')
    return {'projeto': projeto, 'estado': estado, 'precisao': prec, 'voo': _resumo_voo(resumo_fotos(projeto)),
            'pasta_fotos': pasta(projeto, 'images'), 'notas': []}


def gerar_checagem(projeto):
    t = trabalho(projeto)
    if t.get('checagem', {}).get('rodando'):
        return t['checagem']
    ctx = contexto_checagem(projeto)  # erros de uso aparecem já na chamada
    t['checagem'] = {'rodando': True, 'erro': None, 'arquivo': None, 'inicio': time.time()}

    def rodar():
        try:
            import relatorio
            caminho = relatorio.gerar_checagem(ctx, pasta(projeto, 'relatorio_checagem'), os.path.join(WEB, 'logo.png'))
            t['checagem']['arquivo'] = os.path.relpath(caminho, pasta(projeto)).replace(os.sep, '/')
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            t['checagem']['erro'] = '%s: %s' % (type(e).__name__, e)
        t['checagem']['rodando'] = False

    threading.Thread(target=rodar, daemon=True).start()
    return t['checagem']


def situacao_checagem(projeto):
    d = pasta(projeto, 'relatorio_checagem')
    pdfs = [f for f in os.listdir(d) if f.lower().endswith('.pdf')] if os.path.isdir(d) else []
    existente = {'arquivo': 'relatorio_checagem/' + pdfs[0], 'data': os.path.getmtime(os.path.join(d, pdfs[0]))} if pdfs else None
    return {'trabalho': trabalho(projeto).get('checagem'), 'existente': existente}


def abrir_no_windows(projeto, rel):
    base = os.path.realpath(pasta(projeto))
    alvo = os.path.realpath(os.path.join(base, *(rel or '').split('/')))
    if not alvo.startswith(base) or not os.path.exists(alvo):
        raise ErroUsuario('Arquivo não encontrado.')
    os.startfile(alvo)


# ---------------------------------------------------------------- HTTP

TIPOS = {'.html': 'text/html; charset=utf-8', '.js': 'application/javascript; charset=utf-8',
         '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml', '.png': 'image/png'}


class Manipulador(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _enviar(self, codigo, corpo, tipo='application/json; charset=utf-8', cache=False):
        if isinstance(corpo, (dict, list)):
            corpo = json.dumps(corpo, ensure_ascii=False).encode('utf-8')
        self.send_response(codigo)
        self.send_header('Content-Type', tipo)
        self.send_header('Content-Length', str(len(corpo)))
        self.send_header('Cache-Control', 'max-age=3600' if cache else 'no-store')
        self.end_headers()
        self.wfile.write(corpo)

    def _json(self):
        n = int(self.headers.get('Content-Length') or 0)
        return json.loads(self.rfile.read(n) or b'{}')

    def do_GET(self):
        self._tratar('GET')

    def do_POST(self):
        self._tratar('POST')

    def _tratar(self, metodo):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        partes = [p for p in url.path.split('/') if p]
        try:
            if metodo == 'GET' and (not partes or partes[0] in ('index.html',)):
                return self._estatico('index.html')
            if metodo == 'GET' and len(partes) == 1 and partes[0] in ('app.js', 'estilo.css', 'logo.png'):
                return self._estatico(partes[0])
            if partes[:1] != ['api']:
                return self._enviar(404, {'erro': 'não encontrado'})
            self._api(metodo, partes[1:], q)
        except ErroUsuario as e:
            self._enviar(400, {'erro': str(e)})
        except Exception as e:  # noqa: BLE001
            self._enviar(500, {'erro': '%s: %s' % (type(e).__name__, e)})

    def _estatico(self, nome):
        with open(os.path.join(WEB, nome), 'rb') as f:
            self._enviar(200, f.read(), TIPOS[os.path.splitext(nome)[1]])

    def _api(self, metodo, p, q):
        if p == ['projetos'] and metodo == 'GET':
            return self._enviar(200, listar_projetos())
        if p == ['projetos'] and metodo == 'POST':
            d = self._json()
            return self._enviar(200, criar_projeto(d.get('nome'), d.get('origem'), d.get('arquivos'), d.get('local')))
        if p == ['espaco'] and metodo == 'GET':
            c = q.get('caminho') or PROJETOS
            if not os.path.isdir(c):
                raise ErroUsuario('Pasta não encontrada: %s' % c)
            u = shutil.disk_usage(c)
            return self._enviar(200, {'caminho': os.path.abspath(c), 'livre_gb': u.free / 2**30, 'total_gb': u.total / 2**30,
                                      'padrao': os.path.normcase(os.path.abspath(c)) == os.path.normcase(PROJETOS)})
        if p == ['projetos', 'vincular'] and metodo == 'POST':
            return self._enviar(200, vincular_projeto(self._json().get('caminho')))
        if p == ['escolher'] and metodo == 'POST':
            d = self._json()
            return self._enviar(200, escolher_no_windows(d.get('tipo', 'pasta'), d.get('inicial', '')))
        if p == ['maquina'] and metodo == 'GET':
            return self._enviar(200, verificar_maquina())
        if p == ['atualizacao'] and metodo == 'GET':
            return self._enviar(200, checar_atualizacao())
        if p == ['versao'] and metodo == 'GET':
            versao, odm = _ler_texto(os.path.join(ODM_DIR, 'VERSION')) or '?', _ler_texto(os.path.join(APP, 'VERSION'))
            return self._enviar(200, {'versao': versao, 'odm': odm})
        if p == ['processamentos'] and metodo == 'GET':
            return self._enviar(200, processamentos())
        if p == ['sistema'] and metodo == 'GET':
            return self._enviar(200, sistema())
        if len(p) < 2 or p[0] != 'projeto':
            return self._enviar(404, {'erro': 'rota desconhecida'})
        prj, acao = p[1], '/'.join(p[2:])
        if not disponivel(prj):  # valida o nome e a existência (ex.: excluído em outra janela, unidade desconectada)
            if prj in externos() and metodo == 'POST' and acao in ('localizar', 'excluir'):
                pass  # projeto em outro lugar, inacessível: dá para apontar a pasta nova ou tirar da lista
            elif prj in externos():
                return self._enviar(404, {'erro': 'A pasta do projeto "%s" não está acessível (%s). Conecte a unidade ou use '
                                                  '"Localizar…" na lista de projetos.' % (prj, externos()[prj])})
            else:
                return self._enviar(404, {'erro': 'O projeto "%s" não existe mais (foi excluído ou renomeado).' % prj})
        if metodo == 'GET':
            if acao == '':
                estado = ler_estado(prj)
                t = trabalho(prj)
                return self._enviar(200, {
                    'estado': anotar_pontos(prj, estado), 'fotos': resumo_fotos(prj), 'gcp': situacao_gcp(estado, ler_fotos(prj)),
                    'desfazer': info_desfazer(prj),
                    'sugestoes': resolucoes_sugeridas(resumo_fotos(prj).get('gsd_cm')),
                    'terrenos': [{'id': k, **v} for k, v in TERRENOS.items()],
                    'importacao': t.get('importacao'), 'analise': {k: v for k, v in t.get('analise', {}).items()},
                    'processado': os.path.exists(pasta(prj, 'odm_orthophoto', 'odm_orthophoto.tif')),
                    'rodando': rodando(prj),
                    'roi': resumo_roi(prj, estado) if resumo_fotos(prj).get('analisado') else {'roi': estado.get('roi')},
                })
            if acao == 'log':
                caminho = pasta(prj, 'processamento.log')
                if not os.path.exists(caminho):
                    raise ErroUsuario('Ainda não há registro de processamento.')
                with open(caminho, 'rb') as f:
                    return self._enviar(200, f.read(), 'text/plain; charset=utf-8')
            if acao == 'relatorio':
                return self._enviar(200, situacao_relatorio(prj))
            if acao == 'checagem':
                return self._enviar(200, situacao_checagem(prj))
            if acao == 'estimativa':
                return self._enviar(200, estimativa_projeto(prj))
            if acao == 'gcp/exportar':
                tipo = q.get('tipo', 'gcp')
                corpo = exportar_gcp(prj, tipo).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'text/plain; charset=utf-8')
                self.send_header('Content-Disposition', 'attachment; filename="%s"' % ('%s_pontos.csv' % prj if tipo == 'csv' else 'gcp_list.txt'))
                self.send_header('Content-Length', str(len(corpo)))
                self.end_headers()
                return self.wfile.write(corpo)
            if acao.startswith('orto/tiles/'):
                z, x, y = (int(v) for v in acao[len('orto/tiles/'):].replace('.png', '').split('/'))
                return self._enviar(200, tile_orto(prj, z, x, y), 'image/png', cache=False)
            if acao == 'candidatos':
                return self._enviar(200, candidatos(prj, q.get('ponto')))
            if acao == 'foto':
                return self._enviar(200, recorte_foto(prj, q['nome'], float(q['cx']), float(q['cy']),
                                                      float(q.get('tam', 1200)), int(q.get('saida', 700))),
                                    'image/jpeg', cache=True)
            if acao == 'miniatura':
                return self._enviar(200, miniatura_foto(prj, q['nome'], int(q.get('lado', 240))), 'image/jpeg', cache=True)
            if acao == 'progresso':
                return self._enviar(200, progresso(prj))
            if acao == 'resultados':
                return self._enviar(200, resultados(prj))
            if acao == 'precisao':
                return self._enviar(200, precisao(prj))
            if acao == 'trueortho':
                return self._enviar(200, true_ortho(prj, modo_vegetacao=q.get('modo', 'padrao')))
            if acao == 'orto/preview.png':
                return self._enviar(200, preview_orto(prj), 'image/png')
            if acao == 'orto/recorte':
                return self._enviar(200, recorte_orto(prj, q['ponto'], float(q.get('lado', 6)), int(q.get('saida', 480))),
                                    'image/jpeg')
        else:
            d = self._json()
            if acao == 'analisar':
                analisar_fotos(prj)
                return self._enviar(200, {'ok': True})
            resp_gcp = lambda estado, **extra: dict({'estado': anotar_pontos(prj, estado), 'gcp': situacao_gcp(estado, ler_fotos(prj)),  # noqa: E731
                                                     'desfazer': info_desfazer(prj)}, **extra)
            if acao == 'gcp/importar':
                r = importar_gcp(prj, d.get('caminho'), d.get('epsg') or 'auto')
                return self._enviar(200, resp_gcp(r['estado'], avisos=r['avisos'], formato=r['formato']))
            if acao == 'gcp/papel':
                return self._enviar(200, resp_gcp(definir_papel(prj, d['ponto'], d['papel'])))
            if acao == 'gcp/marcar':
                estado = marcar(prj, d['ponto'], d['foto'], d.get('x', 0), d.get('y', 0), d.get('remover', False))
                return self._enviar(200, resp_gcp(estado))
            if acao == 'gcp/ponto':
                return self._enviar(200, resp_gcp(salvar_ponto(prj, d)))
            if acao == 'gcp/excluir':
                return self._enviar(200, resp_gcp(excluir_ponto(prj, d['ponto'])))
            if acao == 'gcp/limpar':
                return self._enviar(200, resp_gcp(limpar_marcas(prj, d['ponto'])))
            if acao in ('gcp/desfazer', 'gcp/refazer'):
                estado, msg = desfazer(prj, refazer=acao.endswith('refazer'))
                return self._enviar(200, resp_gcp(estado, mensagem=msg))
            if acao == 'parametros':
                with trava(prj):
                    estado = ler_estado(prj)
                    estado['parametros'].update(d)
                    salvar_estado(prj, estado)
                return self._enviar(200, estado['parametros'])
            if acao == 'processar':
                return self._enviar(200, iniciar_processamento(prj, d))
            if acao == 'cancelar':
                return self._enviar(200, cancelar(prj))
            if acao == 'checagem':
                return self._enviar(200, registrar_checagem(prj, d['ponto'], d['u'], d['v'],
                                                            float(d.get('lado', 6)), int(d.get('saida', 480))))
            if acao == 'abrir':
                abrir_no_windows(prj, d.get('caminho', ''))
                return self._enviar(200, {'ok': True})
            if acao == 'roi':
                return self._enviar(200, salvar_roi(prj, d.get('roi')))
            if acao == 'relatorio':
                return self._enviar(200, {'trabalho': gerar_relatorio(prj)})
            if acao == 'checagem/relatorio':  # 'checagem' (acima) registra a marcação de um ponto
                return self._enviar(200, {'trabalho': gerar_checagem(prj)})
            if acao == 'precisao':
                return self._enviar(200, precisao(prj, calcular=True))
            if acao in ('trueortho/iniciar', 'trueortho/cancelar'):
                return self._enviar(200, true_ortho(prj, acao.split('/')[1], d.get('modoVegetacao', 'padrao'),
                                                    bool(d.get('fachadaTransparente'))))
            if acao == 'renomear':
                return self._enviar(200, renomear_projeto(prj, d.get('novo')))
            if acao == 'mover':
                return self._enviar(200, mover_projeto(prj, d.get('destino')))
            if acao == 'localizar':
                return self._enviar(200, localizar_projeto(prj, d.get('caminho')))
            if acao == 'duplicar':
                return self._enviar(200, duplicar_projeto(prj, d.get('novo')))
            if acao == 'excluir':
                return self._enviar(200, excluir_projeto(prj))
            if acao == 'limpar':
                return self._enviar(200, limpar_resultados(prj))
            if acao == 'adicionar_fotos':
                return self._enviar(200, adicionar_fotos(prj, d.get('origem'), d.get('arquivos')))
        self._enviar(404, {'erro': 'rota desconhecida'})


def main():
    os.makedirs(PROJETOS, exist_ok=True)
    recuperar_ao_iniciar()
    servidor = ThreadingHTTPServer(('127.0.0.1', PORTA), Manipulador)
    url = 'http://127.0.0.1:%d/' % PORTA
    print('Interface rodando em %s  (feche esta janela para encerrar)' % url)
    if '--sem-navegador' not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    servidor.serve_forever()


if __name__ == '__main__':
    main()
