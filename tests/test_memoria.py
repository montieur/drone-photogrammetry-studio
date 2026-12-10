import unittest

import ambiente  # noqa: F401
import executor
import memoria

RAM = 31.3


def inst(paginacao_gb, livre=20.0):
    return {'ram_total_gb': RAM, 'ram_livre_gb': 10.0, 'virtual_total_gb': RAM + paginacao_gb, 'virtual_livre_gb': livre}


def cfg(*itens):
    return [{'caminho': c, 'inicial_mb': i, 'maximo_mb': m} for c, i, m in itens]


class Avaliar(unittest.TestCase):
    def test_configuracao_saudavel_nao_gera_aviso(self):
        self.assertEqual(memoria.avaliar(inst(16), cfg(('C:\\pagefile.sys', 16384, 32768)), 60), [])

    def test_arquivo_configurado_mas_inativo(self):
        # caso real: F:\pagefile.sys 16 GB configurado e ignorado no boot; só 2 GB do C: ativos
        a = memoria.avaliar(inst(2), cfg(('C:\\pagefile.sys', 2048, 4096), ('F:\\pagefile.sys', 16384, 40960)), 70)
        titulos = [x['titulo'] for x in a]
        self.assertIn('Arquivo de paginação inativo', titulos)
        self.assertIn('Memória virtual baixa', titulos)

    def test_memoria_virtual_baixa_sem_configuracao_legivel(self):
        a = memoria.avaliar(inst(2), None, 70)
        self.assertEqual([x['titulo'] for x in a], ['Memória virtual baixa'])

    def test_disco_do_windows_apertado(self):
        a = memoria.avaliar(inst(16), cfg(('C:\\pagefile.sys', 16384, 32768)), 30)
        self.assertEqual([x['titulo'] for x in a], ['Disco do Windows apertado'])

    def test_sem_leitura_do_sistema_nao_inventa(self):
        self.assertEqual(memoria.avaliar(None, None, None), [])
        self.assertEqual(memoria.diagnostico_de_falta(None, None), '')

    def test_gerenciado_pelo_windows_nao_acusa_inativo(self):
        # tamanho 0/0 = o Windows decide; não há "pedido" para comparar
        self.assertEqual(memoria.avaliar(inst(16), cfg(('C:\\pagefile.sys', 0, 0)), 60), [])


class DiagnosticoDeFalta(unittest.TestCase):
    def test_texto_cita_o_limite_e_a_causa(self):
        t = memoria.diagnostico_de_falta(inst(2), cfg(('F:\\pagefile.sys', 16384, 40960)), 70)
        self.assertIn('33 GB', t)
        self.assertIn('inativo', t)
        self.assertIn('retome', t)


class FaltouMemoria(unittest.TestCase):
    def test_deteccao(self):
        self.assertTrue(executor.faltou_memoria(1, 'You ran out of memory! Try again'))
        self.assertTrue(executor.faltou_memoria(1, 'std::bad_alloc'))
        self.assertFalse(executor.faltou_memoria(1, 'Not enough photos'))
        self.assertFalse(executor.faltou_memoria(1, None))


class SrsParaLaz(unittest.TestCase):
    def test_elipsoidal_declara_3d(self):
        w = executor.srs_para_laz(31984, 'elipsoidal')
        self.assertIn('ellipsoidal height', w.lower())
        self.assertTrue(w.startswith('PROJCRS'))

    def test_sem_referencia_vertical_so_horizontal(self):
        self.assertEqual(executor.srs_para_laz(31984, None), 'EPSG:31984')
        self.assertEqual(executor.srs_para_laz(31984, 'ortometrica'), 'EPSG:31984')


class LogotipoDoOdm(unittest.TestCase):
    def test_remove_so_o_desenho(self):
        import servidor
        arte = ['[INFO]    MMMMMMMMMMMNNNMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMMNNNMMMMMMMMMMM',
                '[INFO]    MMMMy-.odNMMMMMNy/`/mMMMMMMMMMMMMMMMMMMMMMMm/`/hNMMMMMNdo.-yMMMM',
                '[INFO]    MMMMMMMMMMMMMh/-...-+dMMMm......:+hMMMMs../MMMMMo..sMMMMMMMMMMMM']
        normais = ['[INFO]    ODM app finished - Thu Dec 10 17:14:25  2026', '[INFO]    Running odm_dem stage',
                   '        Working on atlas 2 90%...', 'MMM', '']
        self.assertTrue(all(servidor.eh_logotipo(l) for l in arte))
        self.assertFalse(any(servidor.eh_logotipo(l) for l in normais))


class Parse(unittest.TestCase):
    def test_leitura_real_do_registro(self):
        c = memoria.paginacao_configurada()
        self.assertTrue(c is None or all({'caminho', 'inicial_mb', 'maximo_mb'} <= set(x) for x in c))


if __name__ == '__main__':
    unittest.main()
