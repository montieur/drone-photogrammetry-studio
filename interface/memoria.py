"""Memória do Windows para o processamento: RAM, memória virtual (RAM + arquivo de paginação) e a
configuração do arquivo de paginação.

Por que existe: a texturização do ODM (texrecon) cai com "out of memory" quando a memória virtual
acaba, mesmo com RAM sobrando; e o Windows ignora, no boot, um arquivo de paginação configurado em
disco que ainda não estava pronto (visto num segundo NVMe). Este módulo é o único dono dessa
interpretação: o servidor (avisos antes de processar) e o executor (diagnóstico de falha) só consomem
o que ele devolve.
"""
import ctypes
import sys
from ctypes import wintypes

GB = 2**30


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [('dwLength', wintypes.DWORD), ('dwMemoryLoad', wintypes.DWORD),
                ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]


def instantaneo():
    """{'ram_total_gb', 'ram_livre_gb', 'virtual_total_gb', 'virtual_livre_gb'} agora; None fora do Windows.
    virtual_total é o limite de memória comprometível: RAM + arquivos de paginação realmente ativos."""
    if sys.platform != 'win32':
        return None
    m = _MEMORYSTATUSEX()
    m.dwLength = ctypes.sizeof(m)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
        return None
    return {'ram_total_gb': m.ullTotalPhys / GB, 'ram_livre_gb': m.ullAvailPhys / GB,
            'virtual_total_gb': m.ullTotalPageFile / GB, 'virtual_livre_gb': m.ullAvailPageFile / GB}


def paginacao_configurada():
    """Arquivos de paginação configurados: [{'caminho', 'inicial_mb', 'maximo_mb'}]. Tamanho 0/0 = o
    Windows decide. None se não for possível ler (identidade desconhecida, não "nenhum")."""
    if sys.platform != 'win32':
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r'SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management') as k:
            valores, _ = winreg.QueryValueEx(k, 'PagingFiles')
    except OSError:
        return None
    saida = []
    for linha in valores or []:
        partes = linha.split()
        if len(partes) >= 3 and partes[-1].isdigit() and partes[-2].isdigit():
            saida.append({'caminho': ' '.join(partes[:-2]), 'inicial_mb': int(partes[-2]), 'maximo_mb': int(partes[-1])})
        elif partes:
            saida.append({'caminho': ' '.join(partes), 'inicial_mb': 0, 'maximo_mb': 0})
    return saida


def avaliar(inst, configurado, livre_sistema_gb=None):
    """Achados sobre a memória, do mais grave ao mais leve: [{'nivel': 'erro'|'aviso', 'titulo', 'texto'}].
    inst: instantaneo(); configurado: paginacao_configurada() (ou None); livre_sistema_gb: espaço livre
    no disco do Windows. Funções puras: não tocam o sistema."""
    if not inst:
        return []
    achados = []
    ativo_gb = max(0.0, inst['virtual_total_gb'] - inst['ram_total_gb'])  # arquivos de paginação em uso
    if configurado:
        pedido_gb = sum(c['inicial_mb'] for c in configurado if c['inicial_mb'] > 0) / 1024
        if pedido_gb > ativo_gb + 1:
            achados.append({
                'nivel': 'aviso', 'titulo': 'Arquivo de paginação inativo',
                'texto': ('o Windows está configurado para %.0f GB de arquivo de paginação, mas só %.0f GB estão ativos. Um arquivo em '
                          'disco que não estava pronto no início do boot é ignorado. Deixe um arquivo grande (16 a 32 GB) no disco do '
                          'Windows (C:) e reinicie.' % (pedido_gb, ativo_gb))})
    # a texturização com ~700 fotos de 25 MP pediu ~10 GB de memória virtual além da RAM em uso
    if ativo_gb < 12:
        achados.append({
            'nivel': 'aviso', 'titulo': 'Memória virtual baixa',
            'texto': ('RAM %.0f GB + arquivo de paginação %.0f GB = %.0f GB no total. Voos grandes podem falhar na texturização com '
                      '"out of memory". Aumente o arquivo de paginação (16 a 32 GB) ou use área de interesse menor.'
                      % (inst['ram_total_gb'], ativo_gb, inst['virtual_total_gb']))})
    if livre_sistema_gb is not None and configurado:
        no_sistema = [c for c in configurado if c['caminho'][:2].upper() == 'C:']
        maximo_gb = max((c['maximo_mb'] for c in no_sistema), default=0) / 1024
        if maximo_gb and livre_sistema_gb < maximo_gb + 5:
            achados.append({
                'nivel': 'aviso', 'titulo': 'Disco do Windows apertado',
                'texto': ('só %.0f GB livres em C:, e o arquivo de paginação pode chegar a %.0f GB. Libere espaço ou reduza o tamanho máximo.'
                          % (livre_sistema_gb, maximo_gb))})
    return achados


def diagnostico_de_falta(inst, configurado, livre_sistema_gb=None):
    """Texto para o erro de um processamento que caiu por falta de memória (ou '' se não há o que dizer)."""
    if not inst:
        return ''
    # o processo já saiu: a memória livre agora não diz o que havia na queda, só o limite total é informativo
    partes = ['Faltou memória: o limite deste computador é %.0f GB (RAM %.0f GB + arquivo de paginação).'
              % (inst['virtual_total_gb'], inst['ram_total_gb'])]
    for a in avaliar(inst, configurado, livre_sistema_gb):
        partes.append('%s: %s' % (a['titulo'], a['texto']))
    partes.append('Feche programas pesados e retome: o processamento continua da etapa em que parou.')
    return ' '.join(partes)
