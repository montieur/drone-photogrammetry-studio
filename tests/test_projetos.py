"""Projetos: pasta padrão e fora dela (registro), mover, localizar, vincular e criar em outro local."""
import json
import os
import time
from unittest import mock

import ambiente
import servidor
from PIL import Image

ErroUsuario = servidor.ErroUsuario


class Base(ambiente.TesteComProjetos):
    def setUp(self):
        super().setUp()
        if ' ' in self.raiz:
            self.skipTest('o caminho temporário tem espaços, que o programa recusa de propósito')
        self.outro = os.path.join(self.raiz, 'outro_lugar')
        os.makedirs(self.outro)


class RegistroDeProjetos(Base):
    def test_nomes_validos(self):
        for nome in ('voo_01', 'Cidade-2026', 'a'):
            self.assertTrue(servidor.NOME_VALIDO.match(nome), nome)
        for nome in ('', 'com espaço', 'ação', 'a/b', '..', 'x' * 61):
            self.assertFalse(servidor.NOME_VALIDO.match(nome), nome)

    def test_projeto_fora_da_pasta_padrao_e_encontrado_pelo_registro(self):
        padrao = self.criar_projeto('p1')
        externo = self.criar_projeto('p2', pasta_mae=self.outro)
        servidor._registrar_externo('p2', externo)
        self.assertEqual(servidor.pasta('p1'), padrao)
        self.assertEqual(servidor.pasta('p2'), externo)
        self.assertEqual(servidor.pasta('p2', 'images'), os.path.join(externo, 'images'))
        self.assertEqual(servidor.nomes_projetos(), ['p1', 'p2'])
        self.assertTrue(servidor.disponivel('p2'))

    def test_registro_persiste_em_arquivo_e_sobrevive_a_nova_leitura(self):
        servidor._registrar_externo('p2', os.path.join(self.outro, 'p2'))
        servidor._externos_cache.update(mtime=None, v={})   # simula reiniciar o programa
        self.assertEqual(servidor.externos(), {'p2': os.path.join(self.outro, 'p2')})
        servidor._registrar_externo('p2', None)
        self.assertEqual(servidor.externos(), {})

    def test_projeto_em_unidade_desconectada_aparece_como_indisponivel(self):
        servidor._registrar_externo('fantasma', os.path.join(self.outro, 'nao_existe'))
        lista = {p['nome']: p for p in servidor.listar_projetos()}
        self.assertTrue(lista['fantasma']['indisponivel'])
        self.assertFalse(servidor.disponivel('fantasma'))

    def test_nome_repetido_e_recusado_na_pasta_padrao_e_no_registro(self):
        self.criar_projeto('p1')
        servidor._registrar_externo('p2', os.path.join(self.outro, 'p2'))
        for nome in ('p1', 'p2'):
            with self.assertRaises(ErroUsuario):
                servidor.nome_livre(nome)
        servidor.nome_livre('novo')

    def test_excluir_projeto_inacessivel_so_tira_da_lista(self):
        servidor._registrar_externo('fantasma', os.path.join(self.outro, 'nao_existe'))
        r = servidor.excluir_projeto('fantasma')
        self.assertIn('não foi apagada', r['aviso'])
        self.assertNotIn('fantasma', servidor.externos())

    def test_renomear_projeto_externo_mantem_a_pasta_mae(self):
        servidor._registrar_externo('p2', self.criar_projeto('p2', pasta_mae=self.outro))
        servidor.renomear_projeto('p2', 'p3')
        self.assertEqual(servidor.pasta('p3'), os.path.join(self.outro, 'p3'))
        self.assertTrue(os.path.isdir(os.path.join(self.outro, 'p3')))
        self.assertEqual(servidor.nomes_projetos(), ['p3'])


class UnidadeLenta(Base):
    def test_unidade_que_nao_responde_no_prazo_vale_como_inacessivel_sem_travar(self):
        # numa unidade de rede desconectada o os.path.isdir pode levar dezenas de segundos
        servidor._registrar_externo('lento', os.path.join(self.outro, 'lento'))
        servidor._verificacoes.clear()
        antes = time.time()
        with mock.patch.object(servidor, 'PRAZO_UNIDADE_S', 0.1),                 mock.patch.object(servidor.os.path, 'isdir', side_effect=lambda p: time.sleep(0.8) or True):
            primeira = servidor.disponivel('lento')
            segunda = servidor.disponivel('lento')   # reaproveita a resposta e não abre outra consulta
        self.assertFalse(primeira)
        self.assertFalse(segunda)
        self.assertLess(time.time() - antes, 0.6)

    def test_unidade_que_responde_e_reconhecida_e_a_resposta_expira(self):
        pasta = self.criar_projeto('rapido', pasta_mae=self.outro)
        servidor._registrar_externo('rapido', pasta)
        servidor._verificacoes.clear()
        self.assertTrue(servidor.disponivel('rapido'))
        servidor._verificacoes.clear()
        os.rename(pasta, pasta + '_fora')
        self.assertFalse(servidor.disponivel('rapido'))


class MoverProjeto(Base):
    def projeto_com_caminhos_absolutos(self, nome='voo'):
        base = self.criar_projeto(nome, fotos=2)
        with open(os.path.join(base, 'img_list.txt'), 'w', encoding='utf-8') as f:
            f.write(os.path.join(base, 'images', 'DJI_0000.JPG') + '\n')
        os.makedirs(os.path.join(base, 'opensfm'))
        with open(os.path.join(base, 'opensfm', 'config.json'), 'w', encoding='utf-8') as f:
            json.dump({'pasta': os.path.join(base, 'images')}, f)   # o JSON grava as barras invertidas escapadas
        return base

    def test_mover_no_mesmo_disco_renomeia_e_guarda_a_referencia(self):
        antiga = self.projeto_com_caminhos_absolutos()
        r = servidor.mover_projeto('voo', self.outro)
        nova = os.path.join(self.outro, 'voo')
        self.assertTrue(r['movido'])
        self.assertFalse(os.path.exists(antiga))
        self.assertEqual(servidor.pasta('voo'), nova)
        self.assertEqual(servidor.externos()['voo'], nova)
        self.assertTrue(servidor.disponivel('voo'))

    def test_mover_corrige_os_caminhos_absolutos_gravados_pelo_odm(self):
        self.projeto_com_caminhos_absolutos()
        servidor.mover_projeto('voo', self.outro)
        nova = os.path.join(self.outro, 'voo')
        with open(os.path.join(nova, 'img_list.txt'), encoding='utf-8') as f:
            self.assertEqual(f.read().strip(), os.path.join(nova, 'images', 'DJI_0000.JPG'))
        with open(os.path.join(nova, 'opensfm', 'config.json'), encoding='utf-8') as f:
            self.assertEqual(json.load(f)['pasta'], os.path.join(nova, 'images'))

    def test_voltar_para_a_pasta_padrao_tira_do_registro(self):
        self.projeto_com_caminhos_absolutos()
        servidor.mover_projeto('voo', self.outro)
        servidor.mover_projeto('voo', self.projetos)
        self.assertNotIn('voo', servidor.externos())
        self.assertEqual(servidor.pasta('voo'), os.path.join(self.projetos, 'voo'))
        self.assertTrue(os.path.isdir(os.path.join(self.projetos, 'voo', 'images')))

    def test_recusas(self):
        origem = self.projeto_com_caminhos_absolutos()
        with self.assertRaisesRegex(ErroUsuario, 'não existe'):
            servidor.mover_projeto('voo', os.path.join(self.raiz, 'nao_existe'))
        with self.assertRaisesRegex(ErroUsuario, 'já está nessa pasta'):
            servidor.mover_projeto('voo', self.projetos)
        with self.assertRaisesRegex(ErroUsuario, 'dentro da própria'):
            servidor.mover_projeto('voo', os.path.join(origem, 'images'))
        os.makedirs(os.path.join(self.outro, 'voo'))
        with self.assertRaisesRegex(ErroUsuario, 'Já existe uma pasta'):
            servidor.mover_projeto('voo', self.outro)
        com_espaco = os.path.join(self.raiz, 'com espaco')
        os.makedirs(com_espaco)
        with self.assertRaisesRegex(ErroUsuario, 'espaços'):
            servidor.mover_projeto('voo', com_espaco)
        self.assertTrue(os.path.isdir(origem), 'nenhuma recusa pode mexer no projeto')

    def test_projeto_processando_nao_pode_ser_movido(self):
        origem = self.projeto_com_caminhos_absolutos()
        with mock.patch.object(servidor, 'status_execucao', return_value={'estado': 'rodando'}):
            with self.assertRaisesRegex(ErroUsuario, 'processando'):
                servidor.mover_projeto('voo', self.outro)
        self.assertTrue(os.path.isdir(origem))


class LocalizarEVincular(Base):
    def test_localizar_reaponta_o_projeto_para_a_pasta_nova(self):
        servidor._registrar_externo('voo', os.path.join(self.raiz, 'disco_antigo', 'voo'))
        nova = self.criar_projeto('voo', pasta_mae=self.outro)
        r = servidor.localizar_projeto('voo', nova)
        self.assertEqual(r['local'], nova)
        self.assertTrue(servidor.disponivel('voo'))

    def test_localizar_exige_a_pasta_certa(self):
        vazia = os.path.join(self.outro, 'voo')
        os.makedirs(vazia)
        with self.assertRaisesRegex(ErroUsuario, 'studio.json'):
            servidor.localizar_projeto('voo', vazia)
        outra = self.criar_projeto('outro_nome', pasta_mae=self.outro)
        with self.assertRaisesRegex(ErroUsuario, 'nome do projeto'):
            servidor.localizar_projeto('voo', outra)

    def test_vincular_abre_um_projeto_que_esta_em_outra_pasta(self):
        pasta = self.criar_projeto('recebido', pasta_mae=self.outro)
        r = servidor.vincular_projeto(pasta)
        self.assertEqual(r['nome'], 'recebido')
        self.assertIn('recebido', servidor.nomes_projetos())
        with self.assertRaisesRegex(ErroUsuario, 'Já existe'):
            servidor.vincular_projeto(pasta)

    def test_vincular_recusa_pasta_que_nao_e_projeto_e_nome_invalido(self):
        vazia = os.path.join(self.outro, 'qualquer')
        os.makedirs(vazia)
        with self.assertRaisesRegex(ErroUsuario, 'não parece ser um projeto'):
            servidor.vincular_projeto(vazia)
        ruim = self.criar_projeto('nome_ok', pasta_mae=self.outro)
        renomeada = os.path.join(self.outro, 'nome ruim')
        os.rename(ruim, renomeada)
        with self.assertRaisesRegex(ErroUsuario, 'letras, números'):
            servidor.vincular_projeto(renomeada)


class CriarProjeto(Base):
    def fotos(self, n):
        pasta = os.path.join(self.raiz, 'cartao')
        os.makedirs(pasta, exist_ok=True)
        for i in range(n):
            Image.new('RGB', (64, 48), (i * 20 % 255, 80, 120)).save(os.path.join(pasta, 'DJI_%04d.JPG' % i))
        return pasta

    def esperar_importacao(self, nome):
        limite = time.time() + 15
        while time.time() < limite:
            im = servidor.trabalho(nome).get('importacao') or {}
            if im.get('erro'):
                self.fail(im['erro'])
            if im and im['feito'] >= im['total']:
                return
            time.sleep(0.05)
        self.fail('a importação não terminou')

    def test_cria_na_pasta_padrao(self):
        r = servidor.criar_projeto('novo', self.fotos(6))
        self.assertEqual(r['fotos'], 6)
        self.esperar_importacao('novo')
        self.assertEqual(len(os.listdir(os.path.join(self.projetos, 'novo', 'images'))), 6)
        self.assertNotIn('novo', servidor.externos())

    def test_cria_em_outro_local_e_registra_a_referencia(self):
        servidor.criar_projeto('novo', self.fotos(6), None, self.outro)
        self.esperar_importacao('novo')
        destino = os.path.join(self.outro, 'novo')
        self.assertEqual(servidor.externos()['novo'], destino)
        self.assertEqual(len(os.listdir(os.path.join(destino, 'images'))), 6)
        self.assertTrue(os.path.isfile(os.path.join(destino, 'studio.json')))

    def test_recusas_ao_criar(self):
        with self.assertRaisesRegex(ErroUsuario, 'só 3 fotos'):
            servidor.criar_projeto('novo', self.fotos(3))
        with self.assertRaisesRegex(ErroUsuario, 'não existe'):
            servidor.criar_projeto('novo', self.fotos(6), None, os.path.join(self.raiz, 'nao_existe'))
        with self.assertRaisesRegex(ErroUsuario, 'Nome inválido'):
            servidor.criar_projeto('nome ruim', self.fotos(6))
        self.assertEqual(servidor.nomes_projetos(), [])
        self.assertEqual(servidor.externos(), {})


if __name__ == '__main__':
    import unittest
    unittest.main()
