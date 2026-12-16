import importlib.util
import unittest
from types import SimpleNamespace

import numpy as np

import ambiente  # noqa: F401
import true_ortho as to
import servidor


@unittest.skipUnless(importlib.util.find_spec('rasterio'), 'rasterio só existe no Python do ODM')
class CRSOrtoTrue(unittest.TestCase):
    def test_usa_epsg_projetado_metrico_e_rejeita_graus_ou_pes(self):
        from rasterio.crs import CRS
        self.assertEqual(servidor._epsg_orto_projetado_em_metros(CRS.from_epsg(32725)), 32725)
        self.assertIsNone(servidor._epsg_orto_projetado_em_metros(CRS.from_epsg(4326)))
        self.assertIsNone(servidor._epsg_orto_projetado_em_metros(CRS.from_epsg(2277)))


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


class SuavizarDegrau(unittest.TestCase):
    def serrilhado(self, res=0.04):
        z = np.zeros((200, 260))
        z[:, 130:] = 6.0                                      # degrau reto em x = 130
        rng = np.random.default_rng(5)
        dentes = rng.integers(-6, 7, 200)                      # dentes de até 24 cm na borda
        for i, d in enumerate(dentes):
            z[i, 130 + min(d, 0):130 + max(d, 0) + (1 if d else 0)] = 6.0 if d < 0 else 0.0
        return z, dentes

    def test_apara_dentes_e_deixa_a_borda_reta(self):
        z, dentes = self.serrilhado()
        s = to.suavizar_degrau(z, 0.04)
        pos = (s > 3).argmax(axis=1)                           # posição da borda em cada linha
        antes = (z > 3).argmax(axis=1)
        self.assertLess(pos[20:-20].std(), antes[20:-20].std() / 2)

    def test_so_mexe_onde_ha_degrau(self):
        z = np.random.default_rng(1).normal(0, 0.05, (120, 120)) + 3.0
        self.assertTrue(np.array_equal(to.suavizar_degrau(z, 0.04), z))

    def test_degrau_reto_nao_se_move(self):
        z = np.zeros((100, 100))
        z[:, 50:] = 5.0
        s = to.suavizar_degrau(z, 0.04)
        self.assertTrue(np.array_equal(s, z))


@unittest.skipUnless(importlib.util.find_spec('cv2'), 'OpenCV só existe no Python do ODM')
class EqualizarCor(unittest.TestCase):
    def test_corrige_degrau_de_brilho_entre_fotos_e_preserva_textura(self):
        rng = np.random.default_rng(2)
        ref = np.full((160, 200, 3), 0.5, np.float32)
        textura = rng.integers(-20, 21, (160, 200, 1))
        img = np.clip(128 + textura + np.zeros((160, 200, 3)), 0, 255).astype(np.uint8)
        img[:, 100:] = np.clip(img[:, 100:].astype(int) * 1.2, 0, 255).astype(np.uint8)   # foto mais clara na direita
        ok = np.ones((160, 200), bool)
        out = to.equalizar_cor(img, ref, ok, sigma_px=10)
        esq, dire = out[:, 20:80].mean(), out[:, 120:180].mean()
        self.assertLess(abs(esq - dire), 6)                    # antes: ~32 de diferença
        self.assertGreater(out[:, :, 0].std(), 0.7 * img[:, :100, 0].std())   # textura mantida

    def test_celulas_invalidas_nao_contaminam(self):
        ref = np.full((80, 80, 3), 0.5, np.float32)
        img = np.full((80, 80, 3), 128, np.uint8)
        img[:, :40] = 0                                         # preto: célula sem foto
        ok = np.ones((80, 80), bool)
        ok[:, :40] = False
        out = to.equalizar_cor(img, ref, ok, sigma_px=8)
        self.assertLess(abs(float(out[:, 50:].mean()) - 128), 3)

    def test_regiao_onde_a_referencia_diverge_nao_cria_halo(self):
        ref = np.full((200, 200, 3), 0.5, np.float32)
        ref[80:120, 80:120] = 0.0                              # a referência está borrada/escura sob uma copa
        img = np.full((200, 200, 3), 128, np.uint8)            # a foto está certa em toda parte
        out = to.equalizar_cor(img, ref, np.ones((200, 200), bool), sigma_px=24)
        self.assertLess(abs(float(out[:60, :60].mean()) - 128), 2)        # longe: intacto
        self.assertLess(abs(float(out[60:140, 60:140].mean()) - 128), 10)  # em volta e sob a copa: sem halo

    def test_ganho_e_limitado(self):
        ref = np.full((60, 60, 3), 1.0, np.float32)
        img = np.full((60, 60, 3), 50, np.uint8)
        out = to.equalizar_cor(img, ref, np.ones((60, 60), bool), sigma_px=6)
        self.assertLessEqual(int(out.max()), int(round(50 * to.GANHO_COR[1])) + 1)


class HibridoVegetacao(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec('cv2'), 'OpenCV só existe no Python do ODM')
    def test_mascara_separa_copa_alta_verde_de_telhado_e_grama(self):
        ndsm = np.zeros((120, 120), np.float32)
        rgb = np.full((3, 120, 120), 0.5, np.float32)
        area = np.ones_like(ndsm, dtype=bool)
        ndsm[35:80, 35:80] = 5.0
        rgb[0, 35:80, 35:80] = 0.325
        rgb[1, 35:80, 35:80] = 0.376
        rgb[2, 35:80, 35:80] = 0.194
        ndsm[10:30, 10:30] = 5.0  # guarda-sol ciano: ExG alto, mas sem dominância verde
        rgb[0, 10:30, 10:30] = 0.067
        rgb[1, 10:30, 10:30] = 0.626
        rgb[2, 10:30, 10:30] = 0.88
        ndsm[5:25, 90:110] = 5.0  # telhado alto sem verde
        ndsm[90:110, 90:110] = 0.4  # verde baixo
        rgb[0, 90:110, 90:110] = 0.1
        rgb[1, 90:110, 90:110] = 0.2
        rgb[2, 90:110, 90:110] = 0.1
        exg = 2 * rgb[1] - rgb[0] - rgb[2]
        mascara = to.mascara_vegetacao_hibrida(ndsm, exg, rgb, area, 0.04)
        self.assertTrue(mascara[55, 55])
        self.assertFalse(mascara[15, 15])
        self.assertFalse(mascara[15, 95])
        self.assertFalse(mascara[100, 100])

    def test_mistura_preserva_fora_da_copa_e_amacia_a_borda(self):
        img = np.zeros((60, 60, 3), np.uint8)
        referencia = np.full_like(img, 200)
        mascara = np.zeros((60, 60), bool)
        mascara[20:40, 20:40] = True
        out, aplicada, pixels = to.misturar_vegetacao(img, referencia, mascara, 0.1, faixa_m=0.2)
        self.assertEqual(pixels, 400)
        self.assertEqual(int(out[30, 30, 0]), 200)
        self.assertEqual(int(out[5, 5, 0]), 0)
        self.assertGreater(int(out[19, 30, 0]), 0)
        self.assertLess(int(out[19, 30, 0]), 200)
        self.assertTrue(aplicada[19, 30])
        self.assertFalse(aplicada[5, 5])


class Predios(unittest.TestCase):
    def test_ignora_manchas_finas(self):
        res = 0.05
        n = np.zeros((200, 200))
        n[50:150, 50:150] = 5.0   # 5 m x 5 m
        n[10:12, 10:190] = 6.0    # fio de 10 cm
        m = to.mascara_predios(n, np.zeros_like(n), res)
        self.assertTrue(m[100, 100])
        self.assertFalse(m[11, 100])

    def test_mascara_fachada_pega_quebra_vertical_sem_cortar_miolo_do_telhado(self):
        res = 0.04
        z = np.zeros((160, 160), np.float32)
        z[30:130, 30:130] = 6.0
        area = np.ones_like(z, dtype=bool)
        fachada = to.mascara_fachadas(z, z, np.zeros_like(z), area, res)
        self.assertTrue(fachada.any())
        self.assertFalse(fachada[80, 80])
        self.assertFalse(fachada[10, 10])
        self.assertLess(fachada.sum(), area.sum() * 0.1)

    def test_mascara_fachada_preserva_copa_verde_ao_lado_do_telhado(self):
        from scipy import ndimage as ndi
        res = 0.04
        z = np.zeros((160, 160), np.float32)
        z[30:130, 30:100] = 6.0
        z[55:105, 95:135] = 5.5  # copa alta encostada no beiral
        exg = np.zeros_like(z)
        exg[55:105, 95:135] = 0.2
        area = np.ones_like(z, dtype=bool)
        fachada = to.mascara_fachadas(z, z, exg, area, res)
        vegetacao = ndi.binary_opening(exg > to.EXG_VEGETACAO_HIBRIDA, iterations=2)
        vizinhanca_copa = ndi.binary_dilation(vegetacao, iterations=2)
        self.assertFalse(np.any(fachada & vizinhanca_copa))


TEM_CV2 = importlib.util.find_spec('cv2') is not None


def predio_girado(res, angulo_graus, lado_m=(12.0, 8.0), altura=6.0, rampa_m=1.0, tam=(500, 500), ruido=0.0, seed=1):
    """DSM sintético: prédio retangular girado, com a rampa de ~1 m que o MDS do ODM tem nas bordas."""
    from scipy import ndimage as ndi
    yy, xx = np.mgrid[:tam[0], :tam[1]] * res
    cy, cx = tam[0] * res / 2, tam[1] * res / 2
    a = np.radians(angulo_graus)
    u = (xx - cx) * np.cos(a) + (yy - cy) * np.sin(a)
    v = -(xx - cx) * np.sin(a) + (yy - cy) * np.cos(a)
    real = (np.abs(u) <= lado_m[0] / 2) & (np.abs(v) <= lado_m[1] / 2)
    z = ndi.gaussian_filter(real * altura, rampa_m / 2.5 / res)
    if ruido:
        z = z + np.random.default_rng(seed).normal(0, ruido, z.shape)
    return z, real


@unittest.skipUnless(TEM_CV2, 'OpenCV só existe no Python do ODM')
class PrediosRetilineos(unittest.TestCase):
    def test_contorno_de_retangulo_girado_e_ruidoso_vira_quatro_cantos_retos(self):
        res = 0.1
        t = np.linspace(0, 1, 300, endpoint=False)
        rng = np.random.default_rng(3)
        lados = [np.c_[t * 100, np.zeros(300)], np.c_[np.full(300, 100.0), t * 60],
                 np.c_[100 - t * 100, np.full(300, 60.0)], np.c_[np.zeros(300), 60 - t * 60]]
        pts = np.vstack(lados) + rng.normal(0, 0.4, (1200, 2))
        a = np.radians(23)
        pts = pts @ np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
        poly = to.contorno_retilineo(pts, janela=6.0, trecho_min=15.0, tol=2.0)
        self.assertIsNotNone(poly)
        self.assertEqual(len(poly), 4)
        for i in range(4):
            d0 = poly[(i + 1) % 4] - poly[i]
            d1 = poly[(i + 2) % 4] - poly[(i + 1) % 4]
            self.assertAlmostEqual(float(d0 @ d1) / (np.linalg.norm(d0) * np.linalg.norm(d1)), 0.0, places=6)
        self.assertEqual(res, 0.1)

    def test_predio_em_L_tem_seis_cantos(self):
        pts = np.array([[0, 0], [60, 0], [60, 30], [30, 30], [30, 60], [0, 60]], float)
        denso = np.vstack([np.linspace(pts[i], pts[(i + 1) % 6], 120, endpoint=False) for i in range(6)])
        self.assertEqual(len(to.contorno_retilineo(denso, janela=4.0, trecho_min=10.0, tol=1.0)), 6)

    def test_circulo_nao_e_poligono_de_lados_retos(self):
        a = np.linspace(0, 2 * np.pi, 800, endpoint=False)
        disco = np.c_[60 * np.cos(a), 60 * np.sin(a)]
        self.assertIsNone(to.contorno_retilineo(disco, janela=6.0, trecho_min=8.0, tol=1.5))

    def test_degrau_cai_no_contorno_real_com_borda_reta(self):
        res = 0.1
        for graus in (0, 23, 61):
            z, real = predio_girado(res, graus, ruido=0.08)
            ndsm = z.copy()
            reg, aceito = to.predios_retilineos(to.mascara_predios(ndsm, np.zeros_like(z), res), ndsm, res)
            self.assertTrue(reg.any(), graus)
            iou = (reg & real).sum() / (reg | real).sum()
            self.assertGreater(iou, 0.97, graus)         # contorno regular coincide com o prédio de verdade
            novo = to.degrau_retilineo(z, reg, res)
            alto = novo > 3.0                            # meia altura
            self.assertGreater((alto & real).sum() / (alto | real).sum(), 0.97, graus)
            # fora da faixa da borda nada muda
            longe = np.ones_like(real)
            longe[3:-3, 3:-3] = False
            self.assertTrue(np.array_equal(novo[longe], z[longe]))

    def test_regularizado_e_mais_reto_que_o_afiamento_sozinho(self):
        from scipy import ndimage as ndi
        res = 0.1
        z, real = predio_girado(res, 23, ruido=0.12)
        ndsm = z.copy()
        pred = to.mascara_predios(ndsm, np.zeros_like(z), res)
        reg, aceito = to.predios_retilineos(pred, ndsm, res)
        so_afiado = to.afiar(z, 3)
        regular = to.degrau_retilineo(z, reg, res)

        def erro(zz):    # células de borda do degrau a mais ou a menos que o prédio de verdade
            return ((zz > 3.0) ^ real).sum()
        self.assertLess(erro(regular), erro(so_afiado))
        self.assertIsNotNone(ndi)

    def test_predio_na_borda_da_matriz_e_prediocurvo_ficam_de_fora(self):
        res = 0.1
        z, real = predio_girado(res, 0, tam=(500, 500))
        z[:, :200] = 0
        z[:, 200:230] = 6.0                               # encosta na borda de cima e de baixo
        ndsm = z.copy()
        reg, _ = to.predios_retilineos(to.mascara_predios(ndsm, np.zeros_like(z), res), ndsm, res)
        self.assertFalse(reg[250, 215])
        yy, xx = np.mgrid[:500, :500] * res
        disco = np.hypot(yy - 25, xx - 25) < 6
        zc = np.where(disco, 6.0, 0.0)
        regc, _ = to.predios_retilineos(to.mascara_predios(zc, np.zeros_like(zc), res), zc, res)
        self.assertLess(regc.sum(), disco.sum() * 0.5 + 1)  # círculo não vira retângulo: IoU < 0,85 ou ignorado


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

    def test_vazios_finos_sao_achados_mesmo_com_area_grande_e_o_largo_fica(self):
        res = 0.03
        vazio = np.zeros((400, 400), bool)
        vazio[50, 10:390] = True        # fio de 1 célula e 380 de comprimento: 0,34 m2, mas fino
        vazio[100:104, 10:390] = True   # 4 células de largura (12 cm), 1,4 m2: fino
        vazio[200:300, 100:300] = True  # 3 m x 6 m: largo
        fino = to.vazios_finos(vazio, res)
        self.assertTrue(fino[50, 200] and fino[101, 200])
        self.assertFalse(fino[250, 200])   # miolo do vazio largo
        self.assertFalse(fino[201, 101])   # e a sua borda
        self.assertEqual(int((fino & vazio)[200:300, 100:300].sum()), 0)

    @unittest.skipUnless(importlib.util.find_spec('cv2'), 'OpenCV só existe no Python do ODM')
    def test_preencher_remove_o_fino_grande_e_mantem_o_largo(self):
        res = 0.03
        img = np.full((400, 400, 3), 100, np.uint8)
        vazio = np.zeros((400, 400), bool)
        vazio[100:104, 10:390] = True
        vazio[200:300, 100:300] = True
        _, resto, _ = to.preencher_vazios(img, vazio, res)
        self.assertFalse(resto[101, 200])
        self.assertTrue(resto[250, 200])

    def test_sem_vazio(self):
        img = np.zeros((5, 5, 3), np.uint8)
        out, resto, fr = to.preencher_vazios(img, np.zeros((5, 5), bool), 0.05)
        self.assertEqual(fr, 0.0)
        self.assertFalse(resto.any())

    @unittest.skipUnless(importlib.util.find_spec('cv2'), 'OpenCV só existe no Python do ODM')
    def test_faixa_protegida_de_fachada_nao_e_preenchida(self):
        img = np.full((100, 100, 3), 120, np.uint8)
        vazio = np.zeros((100, 100), bool)
        vazio[40, 10:90] = True
        vazio[15:17, 15:17] = True
        fachada = np.zeros_like(vazio)
        fachada[40, 10:90] = True
        _, resto, _ = to.preencher_vazios(img, vazio, 0.04, protegidos=fachada)
        self.assertTrue(resto[40, 50])
        self.assertFalse(resto[15, 15])


class FotosDominantes(unittest.TestCase):
    def test_faixa_fina_de_outra_foto_volta_para_a_dominante(self):
        cam = np.zeros((40, 40), np.int32)
        cam[:, 20] = 1       # faixa de 1 célula de outra foto (a borda do telhado)
        dom = to.fotos_dominantes(cam)
        self.assertTrue((dom[5:35, 20] == 0).all())

    def test_foto_com_pouca_area_nao_vira_dominante_e_sem_foto_fica_sem(self):
        cam = np.zeros((100, 100), np.int32)
        cam[:2, :2] = 7      # 4 células de 10000: abaixo da fração mínima
        cam[50:, :] = -1
        dom = to.fotos_dominantes(cam)
        self.assertNotIn(7, dom)
        self.assertTrue((dom[60:, :] == -1).all())


class Blocos(unittest.TestCase):
    def test_cobre_a_grade_sem_sobrepor(self):
        linhas, colunas, tam = 2500, 3100, 1200
        cobertura = np.zeros((linhas, colunas), np.uint8)
        for r, c, h, w in to.blocos(linhas, colunas, tam):
            cobertura[r:r + h, c:c + w] += 1
        self.assertTrue((cobertura == 1).all())


if __name__ == '__main__':
    unittest.main()
