"""Relatório PDF de pontos de checagem: gera a partir de um contexto sintético e confere o conteúdo."""
import os
import tempfile
import unittest

import ambiente  # noqa: F401
import precisao
import relatorio

LOGO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'interface', 'web', 'logo.png')


def contexto(pasta, com_checagem=True):
    from PIL import Image
    fotos = os.path.join(pasta, 'images')
    os.makedirs(fotos)
    for i in range(3):
        Image.new('RGB', (1200, 900), (90 + i * 30, 120, 80)).save(os.path.join(fotos, 'f%d.jpg' % i))
    pontos = [{'nome': 'CHK01', 'papel': 'checagem', 'E': 700000.0, 'N': 9000000.0, 'H': 600.0, 'prec_h': 0.01, 'prec_v': 0.02,
               'solucao': 'Fixa'},
              {'nome': 'CHK02', 'papel': 'checagem', 'E': 700100.0, 'N': 9000100.0, 'H': 601.0, 'prec_h': None, 'prec_v': None,
               'solucao': ''}]
    marcas = {n: [{'foto': 'f%d.jpg' % i, 'x': 300 + 100 * i, 'y': 400} for i in range(3)] for n in ('CHK01', 'CHK02')}
    disc = {'CHK01': {'papel': 'checagem', 'E': 0, 'N': 0, 'H': 0, 'dE': 0.03, 'dN': -0.02, 'dH': 0.05, 'fotos': 3,
                      'residuo_px': 0.5, 'angulo': 30.0},
            'CHK02': {'papel': 'checagem', 'E': 0, 'N': 0, 'H': 0, 'dE': -0.01, 'dN': 0.04, 'dH': -0.03, 'fotos': 3,
                      'residuo_px': 0.6, 'angulo': 25.0}}
    d = {k: dict(v, campo=(700000.0, 9000000.0)) for k, v in disc.items()}
    a = precisao.avaliar(d, (700050.0, 9000050.0), 'checagem') if com_checagem else None
    voo = {'data': '01/01/2026', 'hora_inicio': '10:00', 'hora_fim': '10:30', 'camera': 'L3', 'total': 10,
           'resolucao': '6144x4096', 'altura': 120, 'gsd': 1.5}
    return {'projeto': 'teste', 'estado': {'epsg': 31984, 'pontos': pontos, 'marcas': marcas},
            'precisao': {'chave': 'x', 'discrepancias': disc, 'checagem': a, 'controle': None}, 'voo': voo,
            'pasta_fotos': fotos, 'notas': ['Nota de teste.']}


class RelatorioChecagem(unittest.TestCase):
    def test_gera_pdf_com_fichas(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = relatorio.gerar_checagem(contexto(tmp), os.path.join(tmp, 'saida'), LOGO)
            with open(caminho, 'rb') as f:
                self.assertEqual(f.read(5), b'%PDF-')
            self.assertGreater(os.path.getsize(caminho), 5000)
            recortes = [f for f in os.listdir(os.path.join(tmp, 'saida')) if f.startswith('rec_CHK01')]
            self.assertEqual(len(recortes), 3)

    def test_sem_pontos_avaliados_ainda_gera(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = relatorio.gerar_checagem(contexto(tmp, com_checagem=False), os.path.join(tmp, 'saida'), LOGO)
            self.assertTrue(os.path.exists(caminho))


if __name__ == '__main__':
    unittest.main()
