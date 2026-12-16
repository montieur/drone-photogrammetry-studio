import unittest

import ambiente  # noqa: F401
import servidor


def reg(nome, codigo='', solucao=''):
    return {'nome': nome, 'codigo': codigo, 'x': 0, 'y': 0, 'z': 0, 'prec': [None] * 3, 'solucao': solucao}


class RotuloDoPonto(unittest.TestCase):
    def test_codigo_repetido_e_classe_nao_identificador(self):
        regs = [reg('C1', 'PC'), reg('C2', 'PC'), reg('C3', 'PC')]
        self.assertFalse(servidor.codigos_sao_identificadores(regs))

    def test_codigo_distinto_em_todas_as_linhas_identifica(self):
        self.assertTrue(servidor.codigos_sao_identificadores([reg('1', 'GCP_A'), reg('2', 'GCP_B')]))

    def test_codigo_faltando_em_alguma_linha_nao_identifica(self):
        self.assertFalse(servidor.codigos_sao_identificadores([reg('1', 'GCP_A'), reg('2', '')]))

    def test_sem_registros(self):
        self.assertFalse(servidor.codigos_sao_identificadores([]))


class PapelInicial(unittest.TestCase):
    def test_solucoes_precisas_viram_controle(self):
        for s in ('Fixed', 'Fixa', 'RTK Fixed', 'PPK', 'PPP', 'RTX', 'CenterPoint RTX', 'rtx', ''):
            self.assertEqual(servidor.papel_inicial(s, 0.01)[0], 'controle', s)

    def test_solucoes_imprecisas_ou_desconhecidas_ficam_de_fora(self):
        for s in ('Float', 'Flutuante', 'Single', 'DGPS', 'Autonomous', 'SBAS', 'xyz'):
            papel, motivo = servidor.papel_inicial(s, 0.01)
            self.assertEqual(papel, 'ignorar', s)
            self.assertIn(s, motivo)

    def test_precisao_horizontal_ruim_fica_de_fora_mesmo_com_solucao_fixa(self):
        self.assertEqual(servidor.papel_inicial('Fixed', 0.25)[0], 'ignorar')

    def test_precisao_desconhecida_nao_reprova(self):
        self.assertEqual(servidor.papel_inicial('RTX', None)[0], 'controle')


if __name__ == '__main__':
    unittest.main()
