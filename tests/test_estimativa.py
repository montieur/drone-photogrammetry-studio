"""Estimativa de tempo: modelo por etapa, calibração pela máquina e previsão ao vivo."""
import os
import tempfile
import time
import unittest

import ambiente  # noqa: F401  (ajusta o sys.path)
import estimativa

POMBAL = dict(perfil='padrao', fotos=412, mp=20.9, w=5280, h=3956, pc_quality='medium', gpu=True, conc=14,
              dsm=True, dtm=True)
L3 = dict(perfil='padrao', fotos=20, mp=100.7, w=12288, h=8192, pc_quality='medium', gpu=True, conc=14, dsm=True, dtm=True)


class MapaDeProfundidade(unittest.TestCase):
    def test_tamanho_do_mapa_segue_a_conta_do_odm(self):
        # 660 px (21 MP, médio), 768 px (100 MP: o ODM corta pela metade acima de 42 MP) e 1536 px (alta)
        self.assertAlmostEqual(estimativa.mp_mapa(POMBAL), 660 * 495 / 1e6, places=2)
        self.assertAlmostEqual(estimativa.mp_mapa(L3), 768 * 512 / 1e6, places=2)
        self.assertAlmostEqual(estimativa.mp_mapa(dict(L3, pc_quality='high')), 1536 * 1024 / 1e6, places=2)

    def test_registro_antigo_sem_dimensoes_usa_so_os_megapixels(self):
        antigo = dict(perfil='padrao', fotos=412, mp=20.9, gpu=True)
        self.assertAlmostEqual(estimativa.mp_mapa(antigo), estimativa.mp_mapa(POMBAL), delta=0.01)

    def test_perfil_alta_sobe_a_qualidade_da_nuvem(self):
        self.assertGreater(estimativa.mp_mapa(dict(POMBAL, perfil='alta', pc_quality=None)), estimativa.mp_mapa(POMBAL))


class ModeloPorEtapa(unittest.TestCase):
    def test_nuvem_densa_proporcional_aos_pixels_dos_mapas(self):
        fixo = estimativa.BASE['openmvs'][1]
        medio = estimativa.modelo('openmvs', L3) - fixo
        alta = estimativa.modelo('openmvs', dict(L3, pc_quality='high')) - fixo
        self.assertAlmostEqual(alta / medio, 4.0, delta=0.1)

    def test_valores_de_referencia_medidos_nesta_maquina(self):
        # medido: 412 fotos de 21 MP levaram 67 min; 20 fotos de 100 MP em "alta" levaram 11,7 min
        self.assertAlmostEqual(estimativa.modelo('openmvs', POMBAL) / 60, 56, delta=8)
        self.assertAlmostEqual(estimativa.modelo('openmvs', dict(L3, pc_quality='high')) / 60, 13.4, delta=2)

    def test_sem_placa_de_video_a_nuvem_densa_demora_mais(self):
        self.assertGreater(estimativa.modelo('openmvs', dict(POMBAL, gpu=False)), 2 * estimativa.modelo('openmvs', POMBAL))

    def test_perfil_rapido_nao_gera_nuvem_densa(self):
        self.assertLess(estimativa.modelo('openmvs', dict(POMBAL, perfil='rapido')), 60)
        self.assertNotIn('openmvs', estimativa.etapas_que_rodam('rapido', True, True))
        self.assertIn('openmvs', estimativa.etapas_que_rodam('padrao', True, True))

    def test_desligar_o_modelo_3d_economiza_texturizacao_e_malha(self):
        for etapa in ('mvs_texturing', 'odm_meshing'):
            self.assertLess(estimativa.modelo(etapa, dict(POMBAL, modelo_3d=False)), estimativa.modelo(etapa, POMBAL))

    def test_alinhamento_com_sift_na_gpu_fica_mais_lento(self):
        self.assertGreater(estimativa.modelo('opensfm', dict(POMBAL, gpu_extracao=True)), estimativa.modelo('opensfm', POMBAL))

    def test_mais_fotos_demora_mais(self):
        for etapa in ('opensfm', 'openmvs', 'mvs_texturing'):
            self.assertGreater(estimativa.modelo(etapa, POMBAL), estimativa.modelo(etapa, dict(POMBAL, fotos=100)))


class CalibracaoEPrevisaoAoVivo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._antes = estimativa.DESEMPENHO
        estimativa.DESEMPENHO = os.path.join(self._tmp.name, 'desempenho.json')
        self.addCleanup(lambda: setattr(estimativa, 'DESEMPENHO', self._antes))

    def test_sem_historico_a_estimativa_e_a_do_modelo(self):
        r = estimativa.estimar(POMBAL)
        self.assertAlmostEqual(r['total_s'], sum(s for _, s in r['etapas']))
        self.assertIn('estimativa inicial', r['base'])

    def test_historico_corrige_a_estimativa_pela_razao_real_sobre_modelo(self):
        antes = dict(estimativa.estimar(POMBAL)['etapas'])['odm_meshing']
        # um processamento em que a malha levou o dobro do previsto
        real = {e: estimativa.modelo(e, POMBAL) * (2.0 if e == 'odm_meshing' else 1.0) for e in estimativa.ORDEM}
        estimativa.registrar(POMBAL, real)
        depois = dict(estimativa.estimar(POMBAL)['etapas'])['odm_meshing']
        self.assertAlmostEqual(depois / antes, 2.0, delta=0.05)
        self.assertIn('1 processamento', estimativa.estimar(POMBAL)['base'])

    def test_alinhamento_anterior_a_correcao_da_comparacao_nao_distorce_a_calibracao(self):
        # registros sem 'conc_comparacao' tinham o alinhamento muito mais lento: ficam fora da calibração dessa etapa
        estimativa.registrar(POMBAL, {'opensfm': 51892.0, 'odm_meshing': estimativa.modelo('odm_meshing', POMBAL)})
        fatores, _, _ = estimativa.calibracao()
        self.assertNotIn('opensfm', fatores)

    def test_previsao_ao_vivo_reparte_o_que_falta(self):
        t0 = time.time() - 600
        status = {'estado': 'rodando', 'etapa': 'opensfm',
                  'etapas': {'dataset': {'inicio': t0, 'fim': t0 + 60}, 'opensfm': {'inicio': t0 + 60, 'fim': None}}}
        r = estimativa.ao_vivo(POMBAL, status)
        self.assertGreater(r['restante_s'], 0)
        self.assertGreater(r['termino'], time.time())

    def test_processamento_concluido_nao_tem_tempo_restante(self):
        r = estimativa.ao_vivo(POMBAL, {'estado': 'concluido', 'etapa': 'studio_pos', 'etapas': {}})
        self.assertEqual(r['restante_s'], 0)
        self.assertIsNone(r['termino'])


if __name__ == '__main__':
    unittest.main()
