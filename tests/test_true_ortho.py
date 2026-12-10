import importlib.util
import unittest

import numpy as np

import ambiente  # noqa: F401
import true_ortho as to


class Afiar(unittest.TestCase):
    def test_rampa_vira_degrau_e_terreno_plano_nao_muda(self):
        res = 0.05
        z = np.zeros((60, 120))
        z[:, 60:] = 4.0
        rampa = z.copy()
        for i in range(20):  # rampa de 1 m (20 células de 5 cm) entre 0 e 4 m
            rampa[:, 50 + i] = 4.0 * i / 19
        rampa[:, 70:] = 4.0
        s = to.afiar(rampa, raio=6)
        entre = ((s > 0.3) & (s < 3.7)).sum(axis=1).mean()
        self.assertLess(entre, ((rampa > 0.3) & (rampa < 3.7)).sum(axis=1).mean() / 2)
        plano = np.full((30, 30), 5.0)
        self.assertTrue(np.array_equal(to.afiar(plano, raio=6), plano))
        self.assertAlmostEqual(res, 0.05)

    def test_superficie_so_mexe_perto_de_predio(self):
        res = 0.05
        z = np.zeros((200, 200))
        z[60:140, 60:140] = 4.0  # prédio 4 m x 4 m
        ndsm = z.copy()
        exg = np.zeros_like(z)
        s = to.superficie(z, ndsm, exg, res)
        self.assertTrue(np.array_equal(s[:10], z[:10]))  # longe do prédio
        veg = np.full_like(z, 0.5)  # tudo verde: nada é prédio
        self.assertTrue(np.array_equal(to.superficie(z, ndsm, veg, res), z))


class Predios(unittest.TestCase):
    def test_ignora_manchas_finas(self):
        res = 0.05
        n = np.zeros((200, 200))
        n[50:150, 50:150] = 5.0   # 5 m x 5 m
        n[10:12, 10:190] = 6.0    # fio de 10 cm
        m = to.mascara_predios(n, np.zeros_like(n), res)
        self.assertTrue(m[100, 100])
        self.assertFalse(m[11, 100])


class PreencherVazios(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec('cv2'), 'OpenCV só existe no Python do ODM')
    def test_pequeno_preenche_grande_fica(self):
        res = 0.05
        img = np.full((100, 100, 3), 120, np.uint8)
        vazio = np.zeros((100, 100), bool)
        vazio[10:13, 10:13] = True    # 9 células = 0,0225 m2: pequeno
        vazio[40:90, 40:90] = True    # 2500 células = 6,25 m2: grande
        out, resto, fr = to.preencher_vazios(img, vazio, res)
        self.assertFalse(resto[11, 11])
        self.assertTrue(resto[60, 60])
        self.assertGreater(fr, 0)
        self.assertAlmostEqual(int(out[11, 11, 0]), 120, delta=2)  # o inpaint interpola a vizinhança

    def test_sem_vazio(self):
        img = np.zeros((5, 5, 3), np.uint8)
        out, resto, fr = to.preencher_vazios(img, np.zeros((5, 5), bool), 0.05)
        self.assertEqual(fr, 0.0)
        self.assertFalse(resto.any())


class Blocos(unittest.TestCase):
    def test_cobre_a_grade_sem_sobrepor(self):
        linhas, colunas, tam = 2500, 3100, 1200
        cobertura = np.zeros((linhas, colunas), np.uint8)
        for r, c, h, w in to.blocos(linhas, colunas, tam):
            cobertura[r:r + h, c:c + w] += 1
        self.assertTrue((cobertura == 1).all())


if __name__ == '__main__':
    unittest.main()
