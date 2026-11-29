"""Apoio dos testes: importa o servidor e isola a pasta dos projetos numa pasta temporária."""
import json
import os
import sys
import tempfile
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RAIZ, 'interface'))

import servidor  # noqa: E402


class TesteComProjetos(unittest.TestCase):
    """Cada teste roda com uma pasta de projetos própria (servidor.PROJETOS) e registro de projetos externos vazio."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.raiz = os.path.realpath(self._tmp.name)
        self.projetos = os.path.join(self.raiz, 'projetos')
        os.makedirs(self.projetos)
        self._antes = (servidor.PROJETOS, servidor.EXTERNOS)
        servidor.PROJETOS = self.projetos
        servidor.EXTERNOS = os.path.join(self.projetos, 'studio_projetos_externos.json')
        servidor._externos_cache.update(mtime=None, v={})
        servidor.trabalhos.clear()
        self.addCleanup(self._restaurar)

    def _restaurar(self):
        servidor.PROJETOS, servidor.EXTERNOS = self._antes
        servidor._externos_cache.update(mtime=None, v={})
        servidor.trabalhos.clear()

    def criar_projeto(self, nome, pasta_mae=None, fotos=None, estado=None):
        """Cria a pasta de um projeto com o mínimo para o programa reconhecê-lo."""
        base = os.path.join(pasta_mae or self.projetos, nome)
        os.makedirs(os.path.join(base, 'images'))
        for i in range(fotos or 0):
            open(os.path.join(base, 'images', 'DJI_%04d.JPG' % i), 'wb').close()
        with open(os.path.join(base, 'studio.json'), 'w', encoding='utf-8') as f:
            json.dump(estado or {'nome': nome}, f)
        return base


def foto_sintetica(i, w=5280, h=3956, fpx=3659.4, rel=120.0):
    """Metadados de uma foto de drone como o programa os guarda em studio_fotos.json."""
    return {'lat': -6.7758 + (i // 20) * 0.0002, 'lon': -37.8028 + (i % 20) * 0.0002, 'alt': 300.0 + rel, 'rel': rel,
            'yaw': 0.0, 'pitch': -90.0, 'w': w, 'h': h, 'fpx': fpx, 'focal': 12.3, 'camera': 'TESTE',
            'data': '2026:01:01 10:00:%02d' % (i % 60)}
