"""
Gera a tela do passo 4 (parâmetros e estimativa) com um projeto de demonstração de metadados SINTÉTICOS
(nenhuma foto, nenhum dado de cliente), para a documentação. Sobe o servidor numa porta livre com uma pasta de
projetos temporária e fotografa a página com o Microsoft Edge sem janela.

Uso (com o Python do ODM):  python docs/capturar_demo.py <pasta_de_saida> [passo]
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RAIZ, 'interface'))
sys.path.insert(0, os.path.join(RAIZ, 'tests'))

import servidor  # noqa: E402
from ambiente import foto_sintetica  # noqa: E402

saida = os.path.abspath(sys.argv[1])
passo = sys.argv[2] if len(sys.argv) > 2 else '4'
os.makedirs(saida, exist_ok=True)

tmp = tempfile.mkdtemp(prefix='studio_demo_')
servidor.PROJETOS = os.path.join(tmp, 'projetos')
servidor.EXTERNOS = os.path.join(servidor.PROJETOS, 'studio_projetos_externos.json')
nome = 'exemplo_levantamento'
base = os.path.join(servidor.PROJETOS, nome)
os.makedirs(os.path.join(base, 'images'))
# 40 fotos de uma câmera de 100 MP (GSD ~1,25 cm), com RTK fixo, como o de um voo de levantamento
fotos = {}
for i in range(40):
    f = foto_sintetica(i, w=12288, h=8192, fpx=9556.6, rel=119.6)
    f.update(camera='Câmera 100 MP', rtk_flag=50.0, rtk_std_h=0.0024, rtk_std_v=0.0057, alt_tipo='RtkAlt')
    fotos['DJI_%04d.JPG' % i] = f
    open(os.path.join(base, 'images', 'DJI_%04d.JPG' % i), 'wb').close()
with open(os.path.join(base, 'studio_fotos.json'), 'w', encoding='utf-8') as fh:
    json.dump(fotos, fh)
servidor.salvar_estado(nome, servidor.estado_padrao(nome))

http = ThreadingHTTPServer(('127.0.0.1', 0), servidor.Manipulador)
threading.Thread(target=http.serve_forever, daemon=True).start()
porta = http.server_address[1]

edge = next((c for c in (os.path.expandvars(r'%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe'),
                         os.path.expandvars(r'%ProgramFiles%\Microsoft\Edge\Application\msedge.exe')) if os.path.exists(c)), None)
if not edge:
    sys.exit('Microsoft Edge não encontrado.')
arquivo = os.path.join(saida, 'passo_%s_demo.png' % passo)
perfil = tempfile.mkdtemp(prefix='studio_edge_')
subprocess.run([edge, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--force-device-scale-factor=2',
                '--window-size=1600,1700', '--virtual-time-budget=9000', '--user-data-dir=' + perfil,
                '--screenshot=' + arquivo, 'http://127.0.0.1:%d/?projeto=%s&passo=%s' % (porta, nome, passo)],
               check=True, creationflags=0x08000000)
http.shutdown()
print(arquivo, os.path.getsize(arquivo) // 1024, 'KB')
