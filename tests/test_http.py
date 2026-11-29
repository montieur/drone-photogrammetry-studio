"""Teste de fumaça do servidor HTTP: sobe de verdade numa porta livre e consulta as rotas."""
import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import ambiente
import servidor


class ServidorHttp(ambiente.TesteComProjetos):
    def setUp(self):
        super().setUp()
        self.http = ThreadingHTTPServer(('127.0.0.1', 0), servidor.Manipulador)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.url = 'http://127.0.0.1:%d' % self.http.server_address[1]

    def pegar(self, caminho):
        with urllib.request.urlopen(self.url + caminho, timeout=10) as r:
            return r.status, r.headers.get('Content-Type', ''), r.read()

    def test_pagina_inicial_e_arquivos_estaticos(self):
        status, tipo, corpo = self.pegar('/')
        self.assertEqual(status, 200)
        self.assertIn('text/html', tipo)
        self.assertIn(b'<title>', corpo)
        self.assertEqual(self.pegar('/app.js')[0], 200)
        self.assertEqual(self.pegar('/estilo.css')[0], 200)

    def test_versao(self):
        dados = json.loads(self.pegar('/api/versao')[2])
        self.assertRegex(dados['versao'], r'^\d+\.\d+\.\d+$')

    def test_lista_de_projetos_vazia_e_depois_com_um_projeto(self):
        self.assertEqual(json.loads(self.pegar('/api/projetos')[2]), [])
        self.criar_projeto('voo', fotos=5)
        nomes = [p['nome'] for p in json.loads(self.pegar('/api/projetos')[2])]
        self.assertEqual(nomes, ['voo'])

    def test_projeto_inexistente_responde_404_com_mensagem(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.pegar('/api/projeto/nao_existe')
        self.assertEqual(e.exception.code, 404)
        self.assertIn('não existe', json.loads(e.exception.read())['erro'])

    def test_projeto_em_unidade_desconectada_explica_o_que_fazer(self):
        servidor._registrar_externo('fantasma', os.path.join(self.raiz, 'unidade_desconectada', 'fantasma'))
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.pegar('/api/projeto/fantasma')
        self.assertIn('Localizar', json.loads(e.exception.read())['erro'])

    def test_nome_de_projeto_malicioso_e_recusado(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.pegar('/api/projeto/..%2f..%2fWindows')
        self.assertIn(e.exception.code, (400, 404))


if __name__ == '__main__':
    unittest.main()
