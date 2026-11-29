"""
Prepara os prints da documentação: corta o espaço vazio embaixo, recorta o detalhe do visor,
reduz para 2400 px de largura e salva em PNG (telas de formulário) ou JPEG (telas com mapa/foto).

Uso (com o Python do ODM):  python preparar_prints.py <pasta_dos_prints_brutos> <docs/img>
"""
import os
import sys

import numpy as np
from PIL import Image

LARGURA = 2400
JPEG = {'02_fotos_area', '03_pontos_de_controle', '03_visor_cruzeta_lupa', '06_resultados'}


def cortar_fundo(im, margem=48):
    """Remove linhas de fundo liso no fim da imagem (janela maior que o conteúdo)."""
    a = np.asarray(im.convert('RGB')).astype(int)
    fundo = a[-1, -1]
    # coluna 600+: ignora a barra lateral, que vai até o fim da página
    linhas = np.where((np.abs(a[:, 600:] - fundo).sum(axis=2) > 12).any(axis=1))[0]
    if len(linhas) == 0:
        return im
    fim = min(im.height, linhas[-1] + margem)
    return im.crop((0, 0, im.width, fim))


def salvar(im, destino_sem_ext, jpeg):
    if im.width > LARGURA:
        im = im.resize((LARGURA, round(im.height * LARGURA / im.width)), Image.LANCZOS)
    if jpeg:
        caminho = destino_sem_ext + '.jpg'
        im.convert('RGB').save(caminho, 'JPEG', quality=90, optimize=True, progressive=True, subsampling=0)
    else:
        caminho = destino_sem_ext + '.png'
        im.convert('RGB').save(caminho, 'PNG', optimize=True)
    return caminho


def main(origem, destino):
    os.makedirs(destino, exist_ok=True)
    for nome in sorted(os.listdir(origem)):
        if not nome.endswith('.png'):
            continue
        base = os.path.splitext(nome)[0]
        im = Image.open(os.path.join(origem, nome))
        if base == '03_visor_cruzeta_lupa':
            # só o visor: da barra da foto até o fim (coordenadas da captura 2x de 1600 px)
            im = im.crop((1645, 1430, 3118, im.height))
            caminho = salvar(im, os.path.join(destino, '03b_visor_cruzeta_lupa'), True)
        else:
            caminho = salvar(cortar_fundo(im), os.path.join(destino, base), base in JPEG)
        r = Image.open(caminho)
        print('%-36s %4dx%-4d %5d KB' % (os.path.basename(caminho), r.width, r.height, os.path.getsize(caminho) // 1024))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
