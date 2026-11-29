"""Precisão posicional: classe PEC-PCD (Decreto 89.817 / ET-CQDG), tendência, anomalias e geometria."""
import random
import unittest

import ambiente  # noqa: F401
import numpy as np
import precisao


def discrepancias_sinteticas(n, sigma, papel='checagem', semente=7, extras=None):
    """n pontos com erros normais de desvio-padrão sigma (m), espalhados nos quatro quadrantes."""
    rng = random.Random(semente)
    d = {}
    for i in range(n):
        x, y = 1000.0 * (i % 5) - 2000, 1000.0 * (i // 5) - 2000
        d['P%02d' % i] = {'papel': papel, 'dE': rng.gauss(0, sigma), 'dN': rng.gauss(0, sigma), 'dH': rng.gauss(0, sigma),
                          'fotos': 4, 'residuo_px': 0.5, 'campo': (x, y)}
    d.update(extras or {})
    return d


class ClassePecPcd(unittest.TestCase):
    def test_erro_pequeno_atende_a_melhor_classe_em_escala_grande(self):
        erros = np.full(20, 0.02)  # 2 cm
        self.assertEqual(precisao.classe_pec(erros, precisao.PEC_PLANI, 500 / 1000.0), 'A')

    def test_erro_de_um_metro_nao_atende_a_1_para_1000(self):
        self.assertEqual(precisao.classe_pec(np.full(20, 1.0), precisao.PEC_PLANI, 1000 / 1000.0), 'não atende')

    def test_os_dois_criterios_sao_exigidos(self):
        # 1:1000: classe A tem PEC 0,28 m e EP 0,17 m; classe B tem PEC 0,50 m e EP 0,30 m.
        # 18 erros de 0,26 m e 2 de 0,50 m: 90% ficam dentro do PEC da A, mas o EMQ (0,29 m) passa do EP da A.
        erros = np.array([0.26] * 18 + [0.50] * 2)
        self.assertGreaterEqual(np.mean(erros <= 0.28), 0.9)
        self.assertAlmostEqual(precisao._emq(erros), 0.293, places=3)
        self.assertEqual(precisao.classe_pec(erros, precisao.PEC_PLANI, 1.0), 'B')
        # e o inverso: EMQ baixo mas 3 de 20 pontos (15%) fora do PEC reprova a mesma classe
        erros = np.array([0.01] * 17 + [0.40] * 3)
        self.assertLess(precisao._emq(erros), 0.17)
        self.assertEqual(precisao.classe_pec(erros, precisao.PEC_PLANI, 1.0), 'B')

    def test_sem_erros_nao_ha_classe(self):
        self.assertIsNone(precisao.classe_pec(np.array([]), precisao.PEC_PLANI, 1.0))

    def test_altimetria_usa_a_equidistancia(self):
        erros = np.full(20, 0.05)
        self.assertEqual(precisao.classe_pec(erros, precisao.PEC_ALTI, 1.0), 'A')   # curvas de 1 m: EP 0,17 m
        self.assertEqual(precisao.classe_pec(erros, precisao.PEC_ALTI, 0.1), 'não atende')

    def test_classificar_cobre_todas_as_escalas_e_equidistancias(self):
        plani, alti = precisao.classificar_pec(np.full(10, 0.03), np.full(10, 0.05))
        self.assertEqual([s for s, _ in plani], precisao.ESCALAS)
        self.assertEqual([e for e, _ in alti], precisao.EQUIDISTANCIAS)
        self.assertEqual(precisao.classificar_pec(np.full(5, 0.03), np.array([]))[1], [])

    def test_a_classe_melhora_ou_se_mantem_quando_a_escala_diminui(self):
        ordem = ['A', 'B', 'C', 'D', 'não atende']
        plani, _ = precisao.classificar_pec(np.full(20, 0.25), np.array([]))
        indices = [ordem.index(c) for _, c in plani]
        self.assertEqual(indices, sorted(indices, reverse=True))


class Tendencia(unittest.TestCase):
    def test_deslocamento_sistematico_e_detectado(self):
        media, t, tc, tem = precisao.teste_tendencia([0.50, 0.55, 0.45, 0.52, 0.48, 0.51, 0.49, 0.50])
        self.assertTrue(tem)
        self.assertAlmostEqual(media, 0.50, places=2)
        self.assertGreater(abs(t), tc)

    def test_erro_aleatorio_sem_vies_nao_e_tendencia(self):
        v = [0.05, -0.04, 0.03, -0.06, 0.02, -0.01, 0.04, -0.03]
        self.assertFalse(precisao.teste_tendencia(v)[3])

    def test_amostra_menor_que_tres_nao_testa(self):
        self.assertIsNone(precisao.teste_tendencia([0.1, 0.2]))


class AnomaliasEDistribuicao(unittest.TestCase):
    def test_ponto_grosseiro_e_apontado(self):
        d = discrepancias_sinteticas(8, 0.02)
        d['P03'].update(dE=2.0, dN=0.7)
        self.assertEqual(precisao.anomalos(d), ['P03'])

    def test_sem_anomalia_em_dados_bem_comportados(self):
        self.assertEqual(precisao.anomalos(discrepancias_sinteticas(12, 0.02)), [])

    def test_alarme_falso_fica_controlado_em_conjuntos_normais(self):
        # 100 conjuntos de 12 pontos sem nenhum erro grosseiro: o critério simples de 3 desvios acusava ponto
        # bom em quase metade; com a correção de Bonferroni o esperado é ~5% (aceita até 12%)
        falsos = sum(1 for semente in range(100) if precisao.anomalos(discrepancias_sinteticas(12, 0.02, semente=semente)))
        self.assertLessEqual(falsos, 12)

    def test_erro_grosseiro_e_achado_em_qualquer_semente(self):
        for semente in range(30):
            d = discrepancias_sinteticas(12, 0.02, semente=semente)
            d['P07'].update(dE=0.5)
            self.assertIn('P07', precisao.anomalos(d), semente)

    def test_poucos_pontos_nao_permitem_apontar_anomalia(self):
        self.assertEqual(precisao.anomalos(discrepancias_sinteticas(3, 0.02)), [])

    def test_quadrantes_da_distribuicao(self):
        q = precisao.distribuicao(discrepancias_sinteticas(20, 0.02), limites=(0.0, 0.0))
        self.assertEqual(sum(q.values()), 20)
        self.assertTrue(all(v > 0 for v in q.values()))


class AvaliacaoCompleta(unittest.TestCase):
    def test_pontos_de_controle_nao_sao_avaliacao_independente(self):
        r = precisao.avaliar(discrepancias_sinteticas(25, 0.02, papel='controle'), papel='controle')
        self.assertFalse(r['conclusivo'])
        self.assertTrue(any(t == 'nao' and 'independentes' in txt for t, txt in r['observacoes']))

    def test_poucos_pontos_de_checagem_ficam_indicativos(self):
        r = precisao.avaliar(discrepancias_sinteticas(7, 0.02), papel='checagem')
        self.assertFalse(r['conclusivo'])
        self.assertTrue(any(t == 'aviso' and str(precisao.AMOSTRA_MINIMA) in txt for t, txt in r['observacoes']))

    def test_vinte_pontos_de_checagem_bons_dao_resultado_conclusivo(self):
        r = precisao.avaliar(discrepancias_sinteticas(24, 0.02), papel='checagem')
        self.assertTrue(r['conclusivo'])
        self.assertEqual(dict(r['pec_plani'])[1000], 'A')
        self.assertLess(r['emq']['plani'], 0.1)
        self.assertEqual(r['observacoes'], [('ok', 'Sem tendência significativa nem discrepâncias anômalas.')])

    def test_ponto_anomalo_aparece_nas_observacoes_e_na_classe_sem_ele(self):
        d = discrepancias_sinteticas(22, 0.02)
        d['P05'].update(dE=3.0, dN=1.0)
        r = precisao.avaliar(d, papel='checagem')
        self.assertEqual(r['anomalos'], ['P05'])
        self.assertIn('pec_sem_anomalos', r)
        self.assertEqual(dict(r['pec_sem_anomalos'][0])[1000], 'A')
        self.assertEqual(dict(r['pec_plani'])[1000], 'não atende')

    def test_vies_vertical_e_apontado(self):
        d = discrepancias_sinteticas(22, 0.02)
        for v in d.values():
            v['dH'] += 0.40
        r = precisao.avaliar(d, papel='checagem')
        self.assertTrue(r['tendencia']['H'][3])
        self.assertTrue(any('altitude' in txt for _, txt in r['observacoes']))

    def test_sem_pontos_do_papel_pedido_nao_ha_avaliacao(self):
        self.assertIsNone(precisao.avaliar(discrepancias_sinteticas(5, 0.02, papel='controle'), papel='checagem'))


class SistemaDeCoordenadas(unittest.TestCase):
    def test_epsg_utm_wgs84(self):
        self.assertEqual(precisao._epsg_utm_wgs84('WGS84 UTM 24S'), 32724)
        self.assertEqual(precisao._epsg_utm_wgs84('WGS84 UTM 33N'), 32633)


if __name__ == '__main__':
    unittest.main()
