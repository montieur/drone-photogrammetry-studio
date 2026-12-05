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


if __name__ == '__main__':
    unittest.main()
