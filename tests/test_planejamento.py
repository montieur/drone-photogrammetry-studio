"""Plano das bordas do ortomosaico, resoluções sugeridas, RTK e geometria dos pontos de controle."""
import json
import os

import ambiente
import servidor
from ambiente import foto_sintetica

PARAMETROS = {'perfil': 'padrao', 'bordas': 'alta', 'modelo_3d': True}


class MapaEResolucoes(ambiente.TesteComProjetos):
    def test_largura_do_mapa_de_profundidade_igual_a_do_odm(self):
        self.assertEqual(servidor.px_mapa_profundidade(5280, 3956, 'medium'), 660)
        self.assertEqual(servidor.px_mapa_profundidade(12288, 8192, 'medium'), 768)   # >42 MP: metade
        self.assertEqual(servidor.px_mapa_profundidade(12288, 8192, 'high'), 1536)
        self.assertEqual(servidor.px_mapa_profundidade(1000, 700, 'medium'), 320)     # nunca abaixo de 320 px

    def test_resolucoes_sugeridas_a_partir_do_gsd(self):
        self.assertEqual(servidor.resolucoes_sugeridas(1.2), {'res_orto': 1.5, 'res_mds': 2.5, 'res_mdt': 5})
        self.assertEqual(servidor.resolucoes_sugeridas(3.5), {'res_orto': 4, 'res_mds': 8, 'res_mdt': 15})
        self.assertEqual(servidor.resolucoes_sugeridas(None)['res_orto'], 5)


class PlanoDasBordas(ambiente.TesteComProjetos):
    def voo(self, nome, n, **dims):
        if os.path.isdir(os.path.join(self.projetos, nome)):
            return nome
        base = self.criar_projeto(nome, fotos=n)
        fotos = {'DJI_%04d.JPG' % i: foto_sintetica(i, **dims) for i in range(n)}
        with open(os.path.join(base, 'studio_fotos.json'), 'w', encoding='utf-8') as f:
            json.dump(fotos, f)
        return nome

    def l3(self, n=20):   # 100 MP, GSD ~1,25 cm
        return self.voo('l3', n, w=12288, h=8192, fpx=9556.6, rel=119.6)

    def pombal_like(self, n=412):   # 21 MP, GSD ~3,5 cm
        return self.voo('grande', n, w=5280, h=3956, fpx=3659.4, rel=128.0)

    def argumento(self, plano, nome):
        return plano['args'][plano['args'].index(nome) + 1]

    def test_camera_de_100_mp_sobe_a_nuvem_densa_e_aumenta_a_malha(self):
        plano = servidor.plano_bordas(self.l3(), PARAMETROS)
        self.assertEqual(self.argumento(plano, '--pc-quality'), 'high')
        malha = int(self.argumento(plano, '--mesh-size'))
        self.assertGreater(malha, 200_000)
        self.assertLessEqual(malha, servidor.TETO_VERTICES['alta'])
        self.assertLessEqual(plano['px_terreno_cm'], servidor.ALVO_BORDA_CM['alta'])
        self.assertEqual(plano['avisos'], [])

    def test_voo_grande_so_aumenta_a_malha_e_avisa(self):
        plano = servidor.plano_bordas(self.pombal_like(), PARAMETROS)
        self.assertNotIn('--pc-quality', plano['args'])          # subir a nuvem levaria horas demais
        self.assertEqual(int(self.argumento(plano, '--mesh-size')), servidor.TETO_VERTICES['alta'])
        self.assertTrue(any('nuvem densa' in a for a in plano['avisos']))
        self.assertTrue(any('acima do que foi testado' in a for a in plano['avisos']))

    def test_modo_maximo_aceita_mais_tempo_de_nuvem(self):
        plano = servidor.plano_bordas(self.pombal_like(), dict(PARAMETROS, bordas='maxima'))
        self.assertEqual(self.argumento(plano, '--pc-quality'), 'high')
        self.assertLessEqual(int(self.argumento(plano, '--mesh-size')), servidor.TETO_VERTICES['maxima'])

    def test_modo_padrao_nao_muda_nada_do_odm(self):
        self.assertEqual(servidor.plano_bordas(self.l3(), dict(PARAMETROS, bordas='padrao'))['args'], [])

    def test_sem_modelo_3d_pede_para_pular_a_texturizacao_3d(self):
        plano = servidor.plano_bordas(self.l3(), dict(PARAMETROS, modelo_3d=False))
        self.assertIn('--skip-3dmodel', plano['args'])
        self.assertEqual(servidor.plano_bordas(self.l3(), dict(PARAMETROS, bordas='padrao', modelo_3d=False))['args'],
                         ['--skip-3dmodel'])

    def test_perfil_rapido_nao_usa_nuvem_densa(self):
        plano = servidor.plano_bordas(self.l3(), dict(PARAMETROS, perfil='rapido'))
        self.assertNotIn('--pc-quality', plano['args'])
        self.assertNotIn('--mesh-size', plano['args'])

    def test_menos_fotos_na_area_de_interesse_permitem_uma_nuvem_mais_densa(self):
        projeto = self.pombal_like()
        todas = servidor.plano_bordas(projeto, PARAMETROS)
        so_30 = servidor.plano_bordas(projeto, PARAMETROS, usadas={'DJI_%04d.JPG' % i for i in range(30)})
        self.assertEqual(todas['pc_quality'], 'medium')            # 412 fotos: subir a nuvem levaria horas
        self.assertNotEqual(so_30['pc_quality'], 'medium')         # 30 fotos: cabe
        self.assertLess(so_30['px_terreno_cm'], todas['px_terreno_cm'])

    def test_projeto_sem_fotos_analisadas_nao_pede_nada(self):
        self.criar_projeto('vazio')
        self.assertEqual(servidor.plano_bordas('vazio', PARAMETROS)['args'], [])


class Rtk(ambiente.TesteComProjetos):
    def fotos(self, fixas, flutuantes=0):
        base = {'rtk_std_h': 0.011, 'rtk_std_v': 0.021, 'alt_tipo': 'RtkAlt'}
        return ([dict(base, rtk_flag=50.0) for _ in range(fixas)]
                + [dict(base, rtk_flag=34.0, rtk_std_h=0.3, rtk_std_v=0.5) for _ in range(flutuantes)])

    def test_fotos_com_rtk_fixo_sao_usadas_como_referencia(self):
        r = servidor.resumo_rtk(self.fotos(95, 5))
        self.assertEqual(r['situacao'], {'fixo': 95, 'flutuante': 5})
        self.assertAlmostEqual(r['pct_fixas'], 95.0)
        self.assertAlmostEqual(r['std_h_mediana'], 0.011)       # só as fixas entram na precisão
        self.assertEqual(r['tipos_altitude'], ['RtkAlt'])
        self.assertTrue(r['usar'])

    def test_menos_de_90_por_cento_fixas_nao_vale_como_referencia(self):
        self.assertFalse(servidor.resumo_rtk(self.fotos(80, 20))['usar'])

    def test_foto_sem_rtk_nao_gera_resumo(self):
        self.assertIsNone(servidor.resumo_rtk([{'rtk_flag': None}, {}]))

    def test_leitura_dos_campos_rtk_do_xmp(self):
        xmp = ('<rdf:Description drone-dji:AbsoluteAltitude="+245.512" drone-dji:RtkFlag="50" '
               'drone-dji:RtkStdHgt="0.02135" drone-dji:AltitudeType="RtkAlt" />')
        self.assertEqual(servidor._xmp(xmp, 'RtkFlag'), 50.0)
        self.assertAlmostEqual(servidor._xmp(xmp, 'RtkStdHgt'), 0.02135)
        self.assertEqual(servidor._xmp_texto(xmp, 'AltitudeType'), 'RtkAlt')
        self.assertIsNone(servidor._xmp(xmp, 'RtkStdLon'))


class GeometriaDosPontosDeControle(ambiente.TesteComProjetos):
    def fotos_em_linha(self, espacamento_graus, n=3):
        return {'F%d.JPG' % i: dict(foto_sintetica(i), lat=-6.7758, lon=-37.8028 + i * espacamento_graus, rel=120.0) for i in range(n)}

    ponto = {'nome': 'A', 'lat': -6.7758, 'lon': -37.8028 + 0.0001, 'papel': 'controle', 'E': 1.0, 'N': 2.0, 'H': 3.0}

    def marcas(self, fotos):
        return [{'foto': n, 'x': 100, 'y': 100} for n in fotos]

    def test_fotos_vizinhas_da_mesma_faixa_dao_angulo_pequeno(self):
        fotos = self.fotos_em_linha(0.0001)   # ~11 m entre fotos a 120 m de altura
        self.assertLess(servidor.angulo_marcacoes(fotos, self.ponto, self.marcas(fotos)), servidor.ANGULO_MINIMO)

    def test_fotos_afastadas_dao_angulo_bom(self):
        fotos = self.fotos_em_linha(0.0006)   # ~66 m
        self.assertGreater(servidor.angulo_marcacoes(fotos, self.ponto, self.marcas(fotos)), servidor.ANGULO_MINIMO)

    def test_uma_foto_so_nao_forma_angulo(self):
        fotos = self.fotos_em_linha(0.0001, n=1)
        self.assertIsNone(servidor.angulo_marcacoes(fotos, self.ponto, self.marcas(fotos)))

    def test_status_dos_pontos_avisa_geometria_fraca(self):
        fotos = self.fotos_em_linha(0.0001)
        estado = {'pontos': [self.ponto], 'marcas': {'A': self.marcas(fotos)}, 'roi': None}
        avisos = servidor.situacao_gcp(estado, fotos)['avisos']
        self.assertTrue(any('Geometria fraca em A' in a for a in avisos), avisos)

    def test_status_dos_pontos_sem_aviso_quando_a_geometria_e_boa(self):
        fotos = self.fotos_em_linha(0.0006)
        estado = {'pontos': [self.ponto], 'marcas': {'A': self.marcas(fotos)}, 'roi': None}
        self.assertFalse(any('Geometria' in a for a in servidor.situacao_gcp(estado, fotos)['avisos']))


class AlertaDePontoDestoante(ambiente.TesteComProjetos):
    def projeto_com_residuos(self, erros):
        base = self.criar_projeto('voo')
        os.makedirs(os.path.join(base, 'odm_georeferencing'))
        feicoes = [{'type': 'Feature', 'properties': {'id': nome, 'error': list(e)}} for nome, e in erros.items()]
        with open(os.path.join(base, 'odm_georeferencing', 'ground_control_points.geojson'), 'w') as f:
            json.dump({'type': 'FeatureCollection', 'features': feicoes}, f)
        return 'voo'

    def test_ponto_longe_dos_outros_gera_alerta_em_linguagem_simples(self):
        erros = {'P1': (0.01, 0.02, 0.03), 'P2': (0.02, 0.01, -0.02), 'P3': (-1.9, -0.7, 0.5), 'P4': (0.03, 0.0, 0.01),
                 'P5': (0.0, 0.02, 0.0), 'P6': (0.01, -0.01, 0.02)}
        alertas = servidor.alertas_residuos_gcp(self.projeto_com_residuos(erros))
        self.assertEqual(len(alertas), 1)
        self.assertIn('P3', alertas[0])
        self.assertIn('2,', alertas[0])     # metros com vírgula decimal
        self.assertIn('checagem', alertas[0])

    def test_ajuste_homogeneo_nao_alerta(self):
        erros = {n: (0.02, 0.03, 0.04) for n in ('P1', 'P2', 'P3', 'P4')}
        self.assertEqual(servidor.alertas_residuos_gcp(self.projeto_com_residuos(erros)), [])

    def test_menos_de_tres_pontos_nao_avalia(self):
        self.assertEqual(servidor.alertas_residuos_gcp(self.projeto_com_residuos({'P1': (5, 5, 5), 'P2': (0, 0, 0)})), [])


class LeituraDeArquivosDePontos(ambiente.TesteComProjetos):
    def ler(self, nome, texto):
        caminho = os.path.join(self.raiz, nome)
        with open(caminho, 'w', encoding='utf-8') as f:
            f.write(texto)
        return servidor._ler_registros(caminho)

    def test_csv_com_ponto_e_virgula_e_virgula_decimal(self):
        regs, geo, epsg, _, formato = self.ler('a.csv', 'nome;E;N;H\nP1;632322,659;9250812,505;180,695\nP2;632120,523;9250925,033;182,402\n')
        self.assertEqual([r['nome'] for r in regs], ['P1', 'P2'])
        self.assertAlmostEqual(regs[0]['x'], 632322.659)
        self.assertAlmostEqual(regs[0]['z'], 180.695)
        self.assertFalse(geo)

    def test_txt_separado_por_espacos_sem_cabecalho(self):
        regs, geo, *_ = self.ler('b.txt', 'P1 632322.659 9250812.505 180.695\nP2 632120.523 9250925.033 182.402\n')
        self.assertEqual(len(regs), 2)
        self.assertEqual((regs[1]['x'], regs[1]['y']), (632120.523, 9250925.033))
        self.assertFalse(geo)

    def test_coordenadas_geograficas_sao_reconhecidas(self):
        regs, geo, *_ = self.ler('c.csv', 'id,lat,lon,alt\nA,-6.77608,-37.80264,181.4\nB,-6.7745,-37.8040,182.0\n')
        self.assertTrue(geo)
        self.assertAlmostEqual(regs[0]['x'], -37.80264)   # x = longitude, y = latitude
        self.assertAlmostEqual(regs[0]['y'], -6.77608)


if __name__ == '__main__':
    import unittest
    unittest.main()
