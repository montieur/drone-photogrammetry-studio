"""
Executor de processamento STUDIO.

Roda o ODM de forma independente da interface: fechar o navegador, a interface ou o
programa da bandeja não interrompe o processamento. Tudo o que acontece fica gravado
na pasta do projeto, e a interface relê esses arquivos para acompanhar:

  studio_execucao.json   pedido (argumentos do ODM, fotos fora da área) — escrito pelo servidor
  studio_status.json     estado atual: etapas com horários, PIDs, resultado
  processamento.log      saída completa do ODM
  studio_cancelar        se existir, o executor encerra o ODM
  studio_historico.json  um resumo por processamento

Uso interno:  python executor.py --lancar <pasta_do_projeto>
  (--lancar inicia uma cópia desvinculada com --rodar e sai na hora, para que encerrar
   a interface — que derruba a árvore de processos dela — não alcance o processamento)
"""
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from ctypes import wintypes

SYSTEM32 = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32')
FORA_DA_AREA = 'images_fora_da_area'
LIMITE_DISCO_LIVRE = 3 * 2**30  # abaixo disto o processamento é interrompido com aviso (disco cheio)
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


def disco_critico(pasta_projeto):
    """Unidade sem espaço: a do projeto ou a do Windows. Esta última importa porque o arquivo de paginação
    (pagefile.sys) cresce no C: quando o ODM usa quase toda a RAM, mesmo que o projeto esteja em outro disco."""
    sistema = os.environ.get('SystemDrive', 'C:') + os.sep
    for alvo in dict.fromkeys([pasta_projeto, sistema]):
        try:
            if shutil.disk_usage(alvo).free < LIMITE_DISCO_LIVRE:
                return os.path.splitdrive(os.path.abspath(alvo))[0] or alvo
        except OSError:
            continue
    return None


def faltou_memoria(codigo, ultima_linha):
    """A falha parece falta de memória? O ODM traduz a queda do texrecon (0xC0000409) e outras em
    "You ran out of memory!"; MemoryError/bad_alloc aparecem em etapas Python e C++."""
    texto = (ultima_linha or '').lower()
    return any(t in texto for t in ('out of memory', 'memoryerror', 'bad_alloc', 'cannot allocate memory', 'insufficient memory'))


def gravar_json(caminho, dados):
    tmp = caminho + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    for _ in range(20):  # o leitor pode estar com o arquivo aberto por um instante
        try:
            os.replace(tmp, caminho)
            return
        except PermissionError:
            time.sleep(0.05)


def instalar_protecoes_odm(app):
    """Copia odm_compat/sitecustomize.py para app/venv (idempotente; só este arquivo nosso, nada do ODM é editado).
    Devolve True se instalou ou atualizou."""
    origem = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'odm_compat', 'sitecustomize.py')
    destino = os.path.join(app, 'venv', 'sitecustomize.py')
    if not os.path.isdir(os.path.dirname(destino)) or not os.path.exists(origem):
        return False
    with open(origem, 'rb') as f:
        novo = f.read()
    try:
        with open(destino, 'rb') as f:
            if f.read() == novo:
                return False
    except OSError:
        pass
    with open(destino, 'wb') as f:
        f.write(novo)
    return True


def criacao_processo(pid):
    """Momento de criação do processo (identifica o PID mesmo que o número seja reutilizado)."""
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        c, e, kk, u = (wintypes.FILETIME() for _ in range(4))
        if not k.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(kk), ctypes.byref(u)):
            return None
        return (c.dwHighDateTime << 32) | c.dwLowDateTime
    finally:
        k.CloseHandle(h)


def lancar(pasta_projeto):
    flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
    cmd = [sys.executable, os.path.abspath(__file__), '--rodar', pasta_projeto]
    try:
        subprocess.Popen(cmd, creationflags=flags | CREATE_BREAKAWAY_FROM_JOB, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        subprocess.Popen(cmd, creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def seguir_arquivo(caminho, proc):
    """Linhas (bytes) que o processo escreve em `caminho`, como um `tail -f`; termina quando o processo
    sai e o arquivo foi lido até o fim."""
    with open(caminho, 'rb') as f:
        resto = b''
        while True:
            terminou = proc.poll() is not None  # consultado antes da leitura: o que veio até aqui já está no arquivo
            dados = f.read(65536)
            if dados:
                resto += dados
                *linhas, resto = resto.split(b'\n')
                for linha in linhas:
                    yield linha + b'\n'
                continue
            if terminou:
                if resto:
                    yield resto
                return
            time.sleep(0.2)


def mover_fotos(pasta_projeto, nomes, para_fora):
    imgs = os.path.join(pasta_projeto, 'images')
    fora = os.path.join(pasta_projeto, FORA_DA_AREA)
    os.makedirs(fora, exist_ok=True)
    for n in nomes:
        a, b = (os.path.join(imgs, n), os.path.join(fora, n)) if para_fora else (os.path.join(fora, n), os.path.join(imgs, n))
        if os.path.exists(a) and not os.path.exists(b):
            os.replace(a, b)


def restaurar_fotos(pasta_projeto):
    fora = os.path.join(pasta_projeto, FORA_DA_AREA)
    if os.path.isdir(fora):
        mover_fotos(pasta_projeto, os.listdir(fora), para_fora=False)
        try:
            os.rmdir(fora)
        except OSError:
            pass


def _pdal(pos, pipeline):
    """Roda um pipeline PDAL (lista de estágios). Devolve '' ou a mensagem de erro."""
    caminho = os.path.join(os.environ.get('TEMP', '.'), 'studio_pdal_%d.json' % os.getpid())
    with open(caminho, 'w', encoding='utf-8') as f:
        json.dump(pipeline, f)  # json.dump escapa as barras dos caminhos do Windows
    try:
        r = subprocess.run([os.path.join(pos['bin'], 'pdal.exe'), 'pipeline', caminho],
                           capture_output=True, creationflags=CREATE_NO_WINDOW)
        return '' if r.returncode == 0 else (r.stderr or r.stdout).decode('utf-8', 'replace')[-400:]
    finally:
        os.remove(caminho)


def refazer_mdt(pasta_projeto, pos):
    """Refaz a classificação do solo e o MDT com o CSF (simulação de tecido).

    O SMRF do ODM deixa quadras inteiras de casas como "solo" em área urbana densa (teste com
    412 fotos: 71% da nuvem virou solo e o MDT ficou com os quarteirões). O CSF com tecido de
    2 m tirou praticamente todas as edificações sem achatar o relevo. As classes de edificação
    e vegetação da IA do ODM são mantidas; o que o ODM chamava de solo e o CSF não confirma
    vira "não classificado". O MDT do ODM fica guardado como dtm_odm.tif."""
    csf = pos['mdt_csf']
    laz = os.path.join(pasta_projeto, 'odm_georeferencing', 'odm_georeferenced_model.laz')
    tmp_laz = laz + '.studio.laz'
    erro = _pdal(pos, [
        laz,
        {'type': 'filters.ferry', 'dimensions': 'Classification=>ClasseOriginal'},
        {'type': 'filters.assign', 'value': 'Classification = 1'},
        dict({'type': 'filters.csf', 'step': 0.65, 'iterations': 500}, **csf),
        {'type': 'filters.assign', 'value': [
            'Classification = ClasseOriginal WHERE Classification != 2 && ClasseOriginal != 2',
            'Classification = 1 WHERE Classification != 2 && ClasseOriginal == 2']},
        {'type': 'writers.las', 'filename': tmp_laz, 'compression': True, 'forward': 'all', 'minor_version': 4}])
    if erro:
        if os.path.exists(tmp_laz):
            os.remove(tmp_laz)
        return ['não foi possível reclassificar o solo (o MDT do ODM foi mantido): %s' % erro]
    os.replace(tmp_laz, laz)

    res = pos['mdt_cm'] / 100.0
    pasta_dem = os.path.join(pasta_projeto, 'odm_dem')
    bruto = os.path.join(pasta_dem, 'dtm.studio_bruto.tif')
    erro = _pdal(pos, [
        laz,
        {'type': 'filters.range', 'limits': 'Classification[2:2]'},
        {'type': 'filters.sample', 'radius': min(0.25, res / 2)},
        {'type': 'filters.delaunay'},
        {'type': 'filters.faceraster', 'resolution': res},
        {'type': 'writers.raster', 'filename': bruto, 'nodata': -9999, 'data_type': 'float32'}])
    if erro:
        return ['solo reclassificado com CSF, mas não foi possível gerar o MDT (o do ODM foi mantido): %s' % erro]
    try:
        import numpy as np
        from osgeo import gdal
        from scipy import ndimage
        gdal.UseExceptions()
        # suaviza de leve as facetas da triangulação (gaussiana de 1 pixel, respeitando o vazio)
        ds = gdal.Open(bruto, gdal.GA_Update)
        banda = ds.GetRasterBand(1)
        z = banda.ReadAsArray().astype('float64')
        valido = z != -9999
        peso = ndimage.gaussian_filter(valido.astype('float64'), 1.0)
        suave = ndimage.gaussian_filter(np.where(valido, z, 0.0), 1.0) / np.maximum(peso, 1e-6)
        banda.WriteArray(np.where(valido, suave, -9999).astype('float32'))
        banda.SetNoDataValue(-9999)
        ds = banda = None
        dtm = os.path.join(pasta_dem, 'dtm.tif')
        if os.path.exists(dtm) and not os.path.exists(os.path.join(pasta_dem, 'dtm_odm.tif')):
            os.replace(dtm, os.path.join(pasta_dem, 'dtm_odm.tif'))
        limite = os.path.join(pasta_projeto, 'odm_georeferencing', 'odm_georeferenced_model.bounds.gpkg')
        corte = {'cutlineDSName': limite, 'cropToCutline': True} if os.path.exists(limite) else {}
        tmp = dtm + '.studio.tif'
        gdal.Warp(tmp, bruto, format='COG', dstNodata=-9999, resampleAlg='bilinear',
                  creationOptions=['COMPRESS=DEFLATE', 'BIGTIFF=IF_SAFER', 'PREDICTOR=2'], **corte)
        os.replace(tmp, dtm)
    except Exception as e:  # noqa: BLE001
        dtm, odm = os.path.join(pasta_dem, 'dtm.tif'), os.path.join(pasta_dem, 'dtm_odm.tif')
        if not os.path.exists(dtm) and os.path.exists(odm):
            os.replace(odm, dtm)  # volta o MDT do ODM
        return ['solo reclassificado com CSF, mas não foi possível gerar o MDT (o do ODM foi mantido): %s' % e]
    finally:
        if os.path.exists(bruto):
            os.remove(bruto)
    pos['mdt_cm'] = None  # já está na resolução pedida
    return ['solo reclassificado com CSF (tecido %g m) e MDT refeito a %g cm/pixel; o MDT do ODM ficou em odm_dem/dtm_odm.tif'
            % (csf['resolution'], res * 100)]


def srs_para_laz(epsg, altura_ref):
    """Sistema de coordenadas gravado no LAS 1.4. Com altura elipsoidal conhecida (RTK sem conversão geoidal)
    vai o CRS 3D (WKT2: SIRGAS 2000 UTM + altura elipsoidal), que o LAS 1.4 comporta e o PDAL relê como
    composto; sem referência vertical conhecida fica só o horizontal, sem inventar um datum vertical."""
    if altura_ref == 'elipsoidal':
        try:
            from pyproj import CRS
            return CRS.from_epsg(epsg).to_3d().to_wkt(version='WKT2_2019')
        except Exception:  # noqa: BLE001 - sem o 3D ainda se grava o horizontal
            pass
    return 'EPSG:%d' % epsg


def rotular_sirgas(pasta_projeto, pos):
    """Produtos em SIRGAS 2000 / UTM (referencial oficial do Brasil).

    O ODM entrega sempre em "WGS84 UTM", mas ao converter pontos de controle em SIRGAS 2000 o PROJ usa
    a transformação nula (SIRGAS 2000 -> WGS 84 (1)): as coordenadas ficam idênticas. Aqui só o rótulo
    do sistema muda; grade e valores continuam os mesmos (conferido: geotransform e pixels iguais)."""
    epsg = pos['sirgas_epsg']
    msgs = []
    from osgeo import gdal
    gdal.UseExceptions()
    rasters = [os.path.join(pasta_projeto, 'odm_orthophoto', 'odm_orthophoto.tif')] + [
        os.path.join(pasta_projeto, 'odm_dem', n) for n in ('dsm.tif', 'dtm.tif', 'dtm_odm.tif')]
    for r in [r for r in rasters if os.path.exists(r)]:
        try:
            ds = gdal.Open(r)
            atual = ds.GetSpatialRef()
            if atual is not None and atual.GetAuthorityCode(None) == str(epsg):
                continue
            comp = ds.GetMetadataItem('COMPRESSION', 'IMAGE_STRUCTURE') or 'DEFLATE'
            flutuante = ds.GetRasterBand(1).DataType in (gdal.GDT_Float32, gdal.GDT_Float64)
            ds = None
            opcoes = ['COMPRESS=%s' % comp, 'BIGTIFF=IF_SAFER', 'NUM_THREADS=ALL_CPUS'] + (['PREDICTOR=2'] if flutuante else [])
            tmp = r + '.sirgas.tif'
            gdal.Translate(tmp, r, format='COG', outputSRS='EPSG:%d' % epsg, creationOptions=opcoes)
            os.replace(tmp, r)
            for aux in (r + '.aux.xml',):
                if os.path.exists(aux):
                    os.remove(aux)
        except Exception as e:  # noqa: BLE001
            msgs.append('não foi possível gravar %s em SIRGAS 2000: %s' % (os.path.basename(r), e))
    for laz in (os.path.join(pasta_projeto, 'odm_georeferencing', n) for n in ('odm_georeferenced_model.laz', 'solo.laz')):
        if not os.path.exists(laz):
            continue
        tmp = laz + '.sirgas.laz'
        erro = _pdal(pos, [laz, {'type': 'writers.las', 'filename': tmp, 'a_srs': srs_para_laz(epsg, pos.get('altura_ref')),
                                 'compression': True, 'forward': 'all', 'minor_version': 4}])
        if erro:
            msgs.append('não foi possível gravar %s em SIRGAS 2000: %s' % (os.path.basename(laz), erro))
            if os.path.exists(tmp):
                os.remove(tmp)
        else:
            os.replace(tmp, laz)
    msgs.append('produtos (ortomosaico, MDS, MDT e nuvens LAZ) gravados em SIRGAS 2000 / UTM (EPSG:%d), mesmas coordenadas' % epsg)
    if pos.get('altura_ref') == 'elipsoidal':
        msgs.append('nuvens LAZ (LAS 1.4) com altura elipsoidal SIRGAS 2000 declarada (RTK das fotos, sem conversão geoidal)')
    return msgs


def pos_processar(pasta_projeto, pos):
    """Ajustes depois do ODM. Cada passo é independente: uma falha vira aviso no registro,
    sem derrubar um processamento que já terminou bem."""
    msgs = []
    # o executor roda fora do win32env.bat do ODM: GDAL, PROJ e PDAL precisam achar os próprios DLLs e dados
    if os.path.isdir(pos['bin']):
        os.environ['PATH'] = pos['bin'] + os.pathsep + os.environ.get('PATH', '')
        if hasattr(os, 'add_dll_directory'):
            os.add_dll_directory(pos['bin'])
    for var, sub in (('GDAL_DATA', 'gdal'), ('PROJ_LIB', 'proj'), ('PROJ_DATA', 'proj')):
        dados = os.path.join(pos['bin'], 'data', sub)
        if os.path.isdir(dados):
            os.environ[var] = dados
    if pos.get('mdt_csf') and pos.get('mdt_cm') and os.path.exists(
            os.path.join(pasta_projeto, 'odm_georeferencing', 'odm_georeferenced_model.laz')):
        msgs += refazer_mdt(pasta_projeto, pos)
    dem_odm = pos.get('dem_odm_cm')
    for nome, chave in (('dsm', 'mds_cm'), ('dtm', 'mdt_cm')):
        alvo = pos.get(chave)
        caminho = os.path.join(pasta_projeto, 'odm_dem', '%s.tif' % nome)
        if not alvo or not os.path.exists(caminho) or (dem_odm and alvo <= dem_odm * 1.05):
            continue
        try:
            from osgeo import gdal
            gdal.UseExceptions()
            tmp = caminho + '.studio.tif'
            gdal.Warp(tmp, caminho, xRes=alvo / 100.0, yRes=alvo / 100.0, resampleAlg='average', format='COG',
                      creationOptions=['COMPRESS=DEFLATE', 'BIGTIFF=IF_SAFER', 'PREDICTOR=2'])
            os.replace(tmp, caminho)
            msgs.append('%s reamostrado para %g cm/pixel (média)' % (nome.upper(), alvo))
        except Exception as e:  # noqa: BLE001
            msgs.append('não foi possível reamostrar %s: %s' % (nome.upper(), e))
    laz = os.path.join(pasta_projeto, 'odm_georeferencing', 'odm_georeferenced_model.laz')
    if pos.get('solo_laz') and os.path.exists(laz):
        destino = os.path.join(pasta_projeto, 'odm_georeferencing', 'solo.laz')
        pdal = os.path.join(pos['bin'], 'pdal.exe')
        r = subprocess.run([pdal, 'translate', laz, destino, 'range', '--filters.range.limits=Classification[2:2]'],
                           capture_output=True, creationflags=CREATE_NO_WINDOW)
        if r.returncode == 0 and os.path.exists(destino):
            msgs.append('nuvem só com o solo (classe 2) exportada: odm_georeferencing/solo.laz')
        else:
            msgs.append('não foi possível exportar a nuvem do solo: %s' % r.stderr.decode('utf-8', 'replace')[-300:])
    if pos.get('sirgas_epsg'):
        msgs += rotular_sirgas(pasta_projeto, pos)
    return msgs


class LimiteComparacao:
    """Limita as tarefas paralelas só na comparação de fotos do OpenSfM (match_features).

    No Windows o OpenSfM compara os pares em threads de um único processo; nesta etapa,
    acima de ~4 threads a vazão desaba (teste com 412 fotos: 0,4 s/par com 4 threads,
    mais de 2 s/par com 6 ou 14) e a memória cresce até o Windows começar a espremê-la.
    As outras etapas continuam com a concorrência completa. O OpenSfM lê o config.yaml no
    início de cada comando: o limite entra depois que a extração começou (ela já leu o
    arquivo) e o valor original volta assim que a comparação começa."""

    def __init__(self, pasta_projeto, limite, log):
        self.cfg = os.path.join(pasta_projeto, 'opensfm', 'config.yaml')
        self.limite, self.log = limite, log
        self.original = None

    def _trocar(self, novo):
        with open(self.cfg, encoding='utf-8') as f:
            texto = f.read()
        m = re.search(r'^processes:\s*(\d+)\s*$', texto, re.M)
        if not m:
            return None
        with open(self.cfg, 'w', encoding='utf-8') as f:
            f.write(texto[:m.start(1)] + str(novo) + texto[m.end(1):])
        return int(m.group(1))

    def ver(self, linha):
        try:
            if self.original is None and self.limite and (
                    ('Extracting' in linha and 'features for image' in linha) or 'Detect features already done' in linha):
                anterior = self._trocar(self.limite)
                if anterior and anterior > self.limite:
                    self.original = anterior
                    self.log.write('STUDIO: comparação de fotos limitada a %d tarefas paralelas (as demais etapas usam %d)\n'
                                   % (self.limite, anterior))
                elif anterior:
                    self._trocar(anterior)  # já era menor: deixa como estava
                    self.limite = None
            elif self.original is not None and (re.search(r'Matching \d+ image pairs', linha)
                                                or 'Match features already done' in linha
                                                or re.search(r'Running (\w+) stage', linha)):
                self.restaurar()
        except OSError:
            pass

    def restaurar(self):
        if self.original is not None:
            try:
                self._trocar(self.original)
            except OSError:
                pass
            self.original, self.limite = None, None


def rodar_so_pos(pasta_projeto, pedido):
    """Retomada de um processamento que falhou só nos ajustes finais: o ODM já terminou, então não se
    roda de novo (--rerun-from não conhece essa etapa); refaz apenas os ajustes."""
    caminho_status = os.path.join(pasta_projeto, 'studio_status.json')
    agora = time.time()
    status = dict(pedido['status_anterior'], estado='rodando', fim=None, erro=None, codigo=0,
                  executor_pid=os.getpid(), executor_criacao=criacao_processo(os.getpid()),
                  retomada_de='studio_pos', etapa='studio_pos')
    status['etapas'] = dict(status.get('etapas') or {}, studio_pos={'inicio': agora, 'fim': None})
    gravar_json(caminho_status, status)
    log = open(os.path.join(pasta_projeto, 'processamento.log'), 'a', encoding='utf-8', errors='replace')
    log.write('\n==== STUDIO %s | retomada só dos ajustes finais (o ODM já havia terminado)\n' % time.strftime('%d/%m/%Y %H:%M:%S'))
    try:
        for msg in pos_processar(pasta_projeto, pedido['pos']):
            log.write('STUDIO: %s\n' % msg)
        status['etapas']['studio_pos']['fim'] = time.time()
        status['estado'] = 'concluido'
        if status.get('cfg'):
            # o processamento que falhou só no fim não chegou a registrar seus tempos: sem isso a estimativa
            # não aprende. A retomada dos ajustes mede só ela mesma, então ficam de fora (a texturização
            # pode incluir pausas manuais e os ajustes finais, a retomada).
            try:
                import estimativa
                reais = {k: v['fim'] - v['inicio'] for k, v in status['etapas'].items()
                         if v.get('fim') and k not in ('studio_pos', 'mvs_texturing')}
                estimativa.registrar(status['cfg'], reais)
            except Exception as e:  # noqa: BLE001
                log.write('STUDIO: não foi possível registrar os tempos: %s\n' % e)
    except Exception as e:  # noqa: BLE001 - registrado para a interface
        log.write('STUDIO: erro nos ajustes finais: %s\n' % e)
        status['estado'], status['erro'] = 'falhou', str(e)
    finally:
        status['fim'] = time.time()
        gravar_json(caminho_status, status)
        log.write('==== STUDIO: %s em %s\n' % (status['estado'], time.strftime('%d/%m/%Y %H:%M:%S')))
        log.close()


def rodar(pasta_projeto):
    pedido = json.load(open(os.path.join(pasta_projeto, 'studio_execucao.json'), encoding='utf-8'))
    if pedido.get('so_pos'):
        return rodar_so_pos(pasta_projeto, pedido)
    caminho_status = os.path.join(pasta_projeto, 'studio_status.json')
    caminho_cancelar = os.path.join(pasta_projeto, 'studio_cancelar')
    if os.path.exists(caminho_cancelar):
        os.remove(caminho_cancelar)

    agora = time.time()
    status = {
        'estado': 'preparando', 'inicio': agora, 'fim': None, 'codigo': None,
        'executor_pid': os.getpid(), 'executor_criacao': criacao_processo(os.getpid()),
        'odm_pid': None, 'etapa': None, 'etapas': {}, 'ultima_linha': '', 'linhas': 0,
        'perfil': pedido.get('perfil'), 'fotos_usadas': pedido.get('fotos_usadas'),
        'fotos_total': pedido.get('fotos_total'), 'retomada_de': pedido.get('retomada_de'),
        'roi': pedido.get('roi', False), 'gcp': pedido.get('gcp', 0), 'args': pedido['args'],
        'cfg': pedido.get('cfg'),  # dados para a estimativa de tempo
    }
    gravar_json(caminho_status, status)
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)  # não deixar o PC suspender

    log = open(os.path.join(pasta_projeto, 'processamento.log'), 'a' if pedido.get('retomada_de') else 'w',
               encoding='utf-8', errors='replace')
    log.write('\n==== STUDIO %s | ODM %s\n' % (time.strftime('%d/%m/%Y %H:%M:%S'), ' '.join(pedido['args'])))
    log.flush()
    cancelado = threading.Event()
    disco_cheio = threading.Event()
    proc = None
    try:
        if pedido.get('excluir'):
            mover_fotos(pasta_projeto, pedido['excluir'], para_fora=True)
            log.write('STUDIO: %d fotos fora da área de interesse separadas para este processamento\n' % len(pedido['excluir']))

        # No Windows o os.environ do Python guarda os nomes em maiúsculas: comparar assim.
        # NoDefaultCurrentDirectoryInExePath impediria os .bat do ODM de acharem uns aos outros.
        if instalar_protecoes_odm(pedido['app']):
            log.write('STUDIO: proteções para o Python do ODM instaladas (leitura de EXIF da DJI Mavic 3E)\n')
        remover = {'NODEFAULTCURRENTDIRECTORYINEXEPATH', '_OLD_VIRTUAL_PATH', '_OLD_VIRTUAL_PROMPT',
                   'VIRTUAL_ENV', 'PYTHONPATH', 'PYENVCFG'}
        env = {k: v for k, v in os.environ.items() if k.upper() not in remover}
        env['PATH'] = pedido.get('path_windows') or SYSTEM32
        env['ODM_NONINTERACTIVE'] = '1'
        comspec = os.environ.get('ComSpec', os.path.join(SYSTEM32, 'cmd.exe'))
        # A saída do ODM vai para um arquivo, não para um pipe: se este executor morrer, o ODM continua e
        # termina (com um pipe quebrado ele falhava ao escrever o log, mesmo com o trabalho pronto).
        saida_odm = os.path.join(pasta_projeto, 'odm_saida.log')
        arquivo_odm = open(saida_odm, 'wb')
        proc = subprocess.Popen([comspec, '/c', os.path.join(pedido['app'], 'run.bat')] + pedido['args'],
                                cwd=pedido['app'], env=env, stdin=subprocess.DEVNULL,
                                stdout=arquivo_odm, stderr=subprocess.STDOUT,
                                creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP)
        arquivo_odm.close()
        status.update(estado='rodando', odm_pid=proc.pid, odm_criacao=criacao_processo(proc.pid))
        gravar_json(caminho_status, status)

        def vigiar_cancelamento():
            while proc.poll() is None:
                if os.path.exists(caminho_cancelar):
                    cancelado.set()
                    subprocess.run([os.path.join(SYSTEM32, 'taskkill.exe'), '/PID', str(proc.pid), '/T', '/F'],
                                   capture_output=True, creationflags=CREATE_NO_WINDOW)
                    return
                time.sleep(1)

        threading.Thread(target=vigiar_cancelamento, daemon=True).start()

        ultimo_registro = 0
        terminou_bem = False  # o run.bat sempre sai com código 0; o sucesso real é esta linha do ODM
        limite = LimiteComparacao(pasta_projeto, pedido.get('tarefas_comparacao', 4), log)
        proxima_checagem_disco = 0
        for bruta in seguir_arquivo(saida_odm, proc):
            if time.time() > proxima_checagem_disco and not disco_cheio.is_set():
                proxima_checagem_disco = time.time() + 20
                sem_espaco = disco_critico(pasta_projeto)
                if sem_espaco:
                    # sem espaço o ODM grava arquivos pela metade e este executor não consegue nem registrar o fim
                    disco_cheio.set()
                    status['disco_sem_espaco'] = sem_espaco
                    subprocess.run([os.path.join(SYSTEM32, 'taskkill.exe'), '/PID', str(proc.pid), '/T', '/F'],
                                   capture_output=True, creationflags=CREATE_NO_WINDOW)
            linha = bruta.decode('utf-8', 'replace').rstrip()
            if 'ODM app finished' in linha:
                terminou_bem = True
            log.write(linha + '\n')
            limite.ver(linha)
            log.flush()
            status['linhas'] += 1
            if linha.strip():
                status['ultima_linha'] = linha[-300:]
            m = re.search(r'Running (\w+) stage', linha)
            if m:
                t = time.time()
                if status['etapa'] and status['etapa'] in status['etapas']:
                    status['etapas'][status['etapa']]['fim'] = t
                status['etapa'] = m.group(1)
                status['etapas'][m.group(1)] = {'inicio': t, 'fim': None}
                gravar_json(caminho_status, status)
                ultimo_registro = t
            elif time.time() - ultimo_registro > 3:
                gravar_json(caminho_status, status)
                ultimo_registro = time.time()
        proc.wait()
        limite.restaurar()
        sucesso = proc.returncode == 0 and terminou_bem and not cancelado.is_set() and not disco_cheio.is_set()
        status['codigo'] = proc.returncode if (proc.returncode or sucesso) else 1
        if status['etapa'] in status['etapas'] and sucesso:
            status['etapas'][status['etapa']]['fim'] = time.time()
        if sucesso and pedido.get('pos'):
            # ajustes finais STUDIO: resolução própria de MDS/MDT e nuvem só com o solo
            t = time.time()
            status['etapa'] = 'studio_pos'
            status['etapas']['studio_pos'] = {'inicio': t, 'fim': None}
            gravar_json(caminho_status, status)
            log.write('[INFO]    Running studio_pos stage\n')
            for msg in pos_processar(pasta_projeto, pedido['pos']):
                log.write('STUDIO: %s\n' % msg)
                log.flush()
            status['etapas']['studio_pos']['fim'] = time.time()
        status['estado'] = 'cancelado' if cancelado.is_set() else ('concluido' if sucesso else 'falhou')
        if disco_cheio.is_set():
            status['erro'] = ('Disco cheio: restam menos de %d GB livres em %s. Libere espaço (ou mova o projeto) e retome.'
                              % (LIMITE_DISCO_LIVRE // 2**30, status.get('disco_sem_espaco') or os.path.splitdrive(pasta_projeto)[0]))
            if str(status.get('disco_sem_espaco', '')).upper() == os.environ.get('SystemDrive', 'C:').upper():
                status['erro'] += (' No disco do Windows o espaço costuma ser consumido pelo arquivo de paginação (pagefile.sys) '
                                   'quando a RAM acaba: use uma área de interesse menor ou o perfil Padrão, ou mova o arquivo de paginação '
                                   'para outro disco.')
        elif not sucesso and not cancelado.is_set():
            status['erro'] = status.get('ultima_linha') or 'O ODM terminou sem concluir.'
            if faltou_memoria(proc.returncode, status.get('ultima_linha')):
                import memoria
                extra = memoria.diagnostico_de_falta(memoria.instantaneo(), memoria.paginacao_configurada(),
                                                     shutil.disk_usage(os.environ.get('SystemDrive', 'C:') + os.sep).free / 2**30)
                if extra:
                    status['erro'] += ' — ' + extra
    except Exception as e:  # noqa: BLE001 - registrado para a interface
        log.write('STUDIO: erro no executor: %s\n' % e)
        status['estado'] = 'falhou'
        status['erro'] = str(e)
        if proc and proc.poll() is None:
            subprocess.run([os.path.join(SYSTEM32, 'taskkill.exe'), '/PID', str(proc.pid), '/T', '/F'],
                           capture_output=True, creationflags=CREATE_NO_WINDOW)
    finally:
        restaurar_fotos(pasta_projeto)
        status['fim'] = time.time()
        gravar_json(caminho_status, status)
        log.write('==== STUDIO: %s em %s\n' % (status['estado'], time.strftime('%d/%m/%Y %H:%M:%S')))
        log.close()
        if os.path.exists(caminho_cancelar):
            os.remove(caminho_cancelar)
        historico_path = os.path.join(pasta_projeto, 'studio_historico.json')
        try:
            historico = json.load(open(historico_path, encoding='utf-8'))
        except (OSError, ValueError):
            historico = []
        historico.append({k: status.get(k) for k in ('inicio', 'fim', 'estado', 'perfil', 'fotos_usadas',
                                                     'fotos_total', 'etapa', 'retomada_de', 'roi', 'gcp', 'codigo')})
        gravar_json(historico_path, historico[-50:])
        if status['estado'] == 'concluido' and status.get('cfg') and not pedido.get('so_ajuste'):
            # tempos reais desta máquina: deixam a estimativa dos próximos processamentos mais precisa
            try:
                import estimativa
                estimativa.registrar(status['cfg'], {k: v['fim'] - v['inicio'] for k, v in status['etapas'].items() if v.get('fim')})
            except Exception as e:  # noqa: BLE001
                log_erro = os.path.join(pasta_projeto, 'processamento.log')
                with open(log_erro, 'a', encoding='utf-8') as f:
                    f.write('STUDIO: não foi possível registrar os tempos para a estimativa: %s\n' % e)
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)


if __name__ == '__main__':
    if sys.argv[1] == '--lancar':
        lancar(sys.argv[2])
    elif sys.argv[1] == '--rodar':
        rodar(sys.argv[2])
