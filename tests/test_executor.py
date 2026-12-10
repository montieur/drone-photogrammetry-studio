"""Executor: leitura da saída do ODM por arquivo (sobrevive à morte do executor)."""
import os
import subprocess
import sys
import tempfile
import unittest

import ambiente  # noqa: F401
import executor


class SeguirArquivo(unittest.TestCase):
    def test_entrega_todas_as_linhas_ate_o_processo_sair(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = os.path.join(tmp, 'saida.log')
            with open(caminho, 'wb') as f:
                proc = subprocess.Popen([sys.executable, '-c', 'import time\nfor i in range(5):\n print("linha", i, flush=True)\n time.sleep(0.1)\nprint("sem quebra final", end="")'],
                                        stdout=f)
            linhas = [l.decode().rstrip() for l in executor.seguir_arquivo(caminho, proc)]
            self.assertEqual(linhas, ['linha %d' % i for i in range(5)] + ['sem quebra final'])


class DiscoCritico(unittest.TestCase):
    def test_aponta_a_unidade_sem_espaco_inclusive_a_do_sistema(self):
        from collections import namedtuple
        Uso = namedtuple('Uso', 'total used free')
        espaco = {'projeto': 100 * 2**30, 'C:' + os.sep: 1 * 2**30}
        original = executor.shutil.disk_usage
        executor.shutil.disk_usage = lambda p: Uso(0, 0, espaco.get(p, 100 * 2**30))
        try:
            with tempfile.TemporaryDirectory() as tmp:
                os.environ['SystemDrive'] = 'C:'
                self.assertEqual(executor.disco_critico('projeto'), 'C:')
                espaco['C:' + os.sep] = 50 * 2**30
                self.assertIsNone(executor.disco_critico('projeto'))
        finally:
            executor.shutil.disk_usage = original


class RetomadaSoAjustes(unittest.TestCase):
    def test_refaz_so_os_ajustes_e_mantem_as_etapas_anteriores(self):
        import json
        anterior = {'estado': 'falhou', 'etapa': 'studio_pos', 'erro': 'x', 'cfg': None,
                    'etapas': {'opensfm': {'inicio': 1, 'fim': 5}, 'studio_pos': {'inicio': 5, 'fim': None}}}
        original = executor.pos_processar
        executor.pos_processar = lambda pasta, pos: ['ajuste feito']
        try:
            with tempfile.TemporaryDirectory() as tmp:
                pedido = {'so_pos': True, 'pos': {'bin': tmp}, 'status_anterior': anterior, 'args': []}
                executor.rodar_so_pos(tmp, pedido)
                st = json.load(open(os.path.join(tmp, 'studio_status.json'), encoding='utf-8'))
                self.assertEqual(st['estado'], 'concluido')
                self.assertIsNone(st['erro'])
                self.assertEqual(st['etapas']['opensfm'], {'inicio': 1, 'fim': 5})
                self.assertIsNotNone(st['etapas']['studio_pos']['fim'])
                self.assertIn('ajuste feito', open(os.path.join(tmp, 'processamento.log'), encoding='utf-8').read())
        finally:
            executor.pos_processar = original


if __name__ == '__main__':
    unittest.main()
