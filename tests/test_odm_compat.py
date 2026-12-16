import importlib.util
import io
import os
import sys
import tempfile
import types
import unittest

import ambiente  # noqa: F401
import executor

ARQ = os.path.join(os.path.dirname(os.path.abspath(executor.__file__)), 'odm_compat', 'sitecustomize.py')


def carregar_com_exifread_falso(falso):
    """Carrega sitecustomize.py com um 'exifread' de mentira no lugar do verdadeiro."""
    anterior = sys.modules.get('exifread')
    sys.modules['exifread'] = falso
    try:
        spec = importlib.util.spec_from_file_location('sitecustomize_teste', ARQ)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        if anterior is None:
            del sys.modules['exifread']
        else:
            sys.modules['exifread'] = anterior
    return falso


class ProtecaoExifread(unittest.TestCase):
    def falso(self, comportamento):
        m = types.ModuleType('exifread')
        m.chamadas = []

        def process_file(f, details=True, extract_thumbnail=True, **kw):
            m.chamadas.append(details)
            return comportamento(f, details)
        m.process_file = process_file
        return m

    def test_makernote_que_quebra_repete_sem_makernote_e_devolve_o_resto(self):
        def comportamento(f, details):
            if details:
                raise IndexError('list index out of range')   # o erro real do MakerNote da Mavic 3E
            return {'GPS GPSLatitude': 1}
        m = carregar_com_exifread_falso(self.falso(comportamento))
        r = m.process_file(io.BytesIO(b'x' * 10), details=True)
        self.assertEqual(r, {'GPS GPSLatitude': 1})
        self.assertEqual(m.chamadas, [True, False])

    def test_leitura_normal_nao_muda(self):
        m = carregar_com_exifread_falso(self.falso(lambda f, d: {'ok': d}))
        self.assertEqual(m.process_file(io.BytesIO(b'x'), details=True), {'ok': True})
        self.assertEqual(m.chamadas, [True])

    def test_falha_sem_makernote_continua_falhando(self):
        def comportamento(f, details):
            raise IndexError('arquivo corrompido')
        m = carregar_com_exifread_falso(self.falso(comportamento))
        with self.assertRaises(IndexError):
            m.process_file(io.BytesIO(b'x'), details=False)

    def test_nao_embrulha_duas_vezes(self):
        m = self.falso(lambda f, d: {})
        carregar_com_exifread_falso(m)
        primeira = m.process_file
        spec = importlib.util.spec_from_file_location('sitecustomize_teste2', ARQ)
        mod = importlib.util.module_from_spec(spec)
        sys.modules['exifread'] = m
        try:
            spec.loader.exec_module(mod)
        finally:
            del sys.modules['exifread']
        self.assertIs(m.process_file, primeira)


class InstalacaoDasProtecoes(unittest.TestCase):
    def test_instala_atualiza_e_e_idempotente(self):
        with tempfile.TemporaryDirectory() as app:
            os.makedirs(os.path.join(app, 'venv'))
            destino = os.path.join(app, 'venv', 'sitecustomize.py')
            self.assertTrue(executor.instalar_protecoes_odm(app))
            self.assertEqual(open(destino, 'rb').read(), open(ARQ, 'rb').read())
            self.assertFalse(executor.instalar_protecoes_odm(app))   # já em dia
            open(destino, 'wb').write(b'# velho')
            self.assertTrue(executor.instalar_protecoes_odm(app))    # desatualizado: troca
            self.assertEqual(open(destino, 'rb').read(), open(ARQ, 'rb').read())

    def test_sem_venv_nao_faz_nada(self):
        with tempfile.TemporaryDirectory() as app:
            self.assertFalse(executor.instalar_protecoes_odm(app))
            self.assertFalse(os.path.exists(os.path.join(app, 'venv')))


if __name__ == '__main__':
    unittest.main()
