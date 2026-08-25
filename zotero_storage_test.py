#!/usr/bin/env python3
"""Testes do zotero_storage. So stdlib: python3 zotero_storage_test.py"""

import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import zotero_storage as z

ESQUEMA = """
CREATE TABLE fields (fieldID INTEGER PRIMARY KEY, fieldName TEXT);
CREATE TABLE items (itemID INTEGER PRIMARY KEY, key TEXT);
CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value);
CREATE TABLE itemData (itemID INT, fieldID INT, valueID INT, PRIMARY KEY (itemID, fieldID));
CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE itemTags (itemID INT, tagID INT, PRIMARY KEY (itemID, tagID));
CREATE TABLE itemAttachments (itemID INTEGER PRIMARY KEY, parentItemID INT, contentType TEXT, path TEXT);
CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
CREATE TABLE collectionItems (collectionID INT, itemID INT);
"""


def banco_falso():
    con = sqlite3.connect(":memory:")
    con.executescript(ESQUEMA)
    con.execute("INSERT INTO fields VALUES (1, 'title')")
    return con


def add_item(con, item_id, chave, titulo=""):
    con.execute("INSERT INTO items (itemID, key) VALUES (?, ?)", (item_id, chave))
    if titulo:
        cur = con.execute("INSERT INTO itemDataValues (value) VALUES (?)", (titulo,))
        con.execute("INSERT INTO itemData VALUES (?, 1, ?)", (item_id, cur.lastrowid))


def add_pdf(con, att_id, pai_id, att_key, nome_arquivo="artigo.pdf"):
    con.execute(
        "INSERT INTO itemAttachments VALUES (?, ?, 'application/pdf', ?)",
        (att_id, pai_id, "storage:%s" % nome_arquivo),
    )
    add_item(con, att_id, att_key)


def add_tag(con, item_id, nome):
    linha = con.execute("SELECT tagID FROM tags WHERE name = ?", (nome,)).fetchone()
    tag = linha[0] if linha else con.execute(
        "INSERT INTO tags (name) VALUES (?)", (nome,)).lastrowid
    con.execute("INSERT INTO itemTags VALUES (?, ?)", (item_id, tag))


def cfg_teste(storage):
    return {
        "banco": "",
        "storage": storage,
        "tags_protegidas": ["lido", "livro", "premiado"],
        "colecoes_protegidas": {3: "Para Ler", 9: "sporobolus", 10: "pesagem 3d"},
    }


class TestCandidatos(unittest.TestCase):
    def setUp(self):
        self.con = banco_falso()
        self.pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        self.cfg = cfg_teste(self.pasta.name)

    def test_pdf_sem_tag_lido_e_candidato(self):
        add_item(self.con, 1, "PAI00001", "Nao lido ainda")
        add_pdf(self.con, 2, 1, "ATT00001")
        achados = z.candidatos(self.con, self.cfg)
        self.assertEqual(len(achados), 1)
        self.assertEqual(achados[0]["att_key"], "ATT00001")

    def test_tag_lido_protege_o_item(self):
        add_item(self.con, 1, "PAI00001", "Ja li")
        add_pdf(self.con, 2, 1, "ATT00001")
        add_tag(self.con, 1, "lido")
        self.assertEqual(z.candidatos(self.con, self.cfg), [])

    def test_colecao_protegida_impede_mesmo_sem_tag(self):
        add_item(self.con, 1, "PAI00001", "Fila de sporobolus")
        add_pdf(self.con, 2, 1, "ATT00001")
        self.con.execute("INSERT INTO collectionItems VALUES (9, 1)")
        self.assertEqual(z.candidatos(self.con, self.cfg), [])

    def test_lixeira_fica_fora(self):
        add_item(self.con, 1, "PAI00001", "Apagado")
        add_pdf(self.con, 2, 1, "ATT00001")
        self.con.execute("INSERT INTO deletedItems VALUES (1)")
        self.assertEqual(z.candidatos(self.con, self.cfg), [])

    def test_tamanho_le_o_arquivo_em_disco(self):
        add_item(self.con, 1, "PAI00001", "Com PDF de verdade")
        add_pdf(self.con, 2, 1, "ATT00001", "artigo.pdf")
        pasta_att = os.path.join(self.pasta.name, "ATT00001")
        os.makedirs(pasta_att)
        with open(os.path.join(pasta_att, "artigo.pdf"), "wb") as arq:
            arq.write(b"x" * 1234)
        achados = z.candidatos(self.con, self.cfg)
        self.assertEqual(achados[0]["tamanho"], 1234)

    def test_arquivo_ausente_no_disco_nao_quebra(self):
        add_item(self.con, 1, "PAI00001", "PDF sumiu do disco")
        add_pdf(self.con, 2, 1, "ATT00001")
        achados = z.candidatos(self.con, self.cfg)
        self.assertEqual(achados[0]["tamanho"], 0)

    def test_tag_livro_protege_o_item(self):
        add_item(self.con, 1, "PAI00001", "Livro de referencia")
        add_pdf(self.con, 2, 1, "ATT00001")
        add_tag(self.con, 1, "livro")
        self.assertEqual(z.candidatos(self.con, self.cfg), [])

    def test_pdf_solto_sem_item_pai_usa_as_proprias_tags(self):
        """Ex: 'Entomologia agricola', PDF standalone marcado 'livro' — o
        attachment E o item de referencia, nao ha item pai separado."""
        self.con.execute(
            "INSERT INTO itemAttachments VALUES (9, NULL, 'application/pdf', 'storage:livro.pdf')")
        add_item(self.con, 9, "LIVRO001", "Entomologia agricola")
        add_tag(self.con, 9, "livro")
        self.assertEqual(z.candidatos(self.con, self.cfg), [])

    def test_pdf_solto_sem_tag_protegida_ainda_e_candidato(self):
        self.con.execute(
            "INSERT INTO itemAttachments VALUES (9, NULL, 'application/pdf', 'storage:solto.pdf')")
        add_item(self.con, 9, "SOLTO001", "PDF solto qualquer")
        achados = z.candidatos(self.con, self.cfg)
        self.assertEqual(len(achados), 1)
        self.assertEqual(achados[0]["att_key"], "SOLTO001")


def resposta_falsa(status, corpo):
    r = mock.MagicMock()
    r.status = status
    r.read.return_value = corpo
    r.__enter__.return_value = r
    r.__exit__.return_value = False
    return r


class TestApiApagar(unittest.TestCase):
    def test_apagar_usa_versao_atual_no_header(self):
        respostas = [
            resposta_falsa(200, json.dumps({"version": 42}).encode()),
            resposta_falsa(204, b""),
        ]
        chamadas = []

        def urlopen_falso(req):
            chamadas.append(req)
            return respostas.pop(0)

        with mock.patch("urllib.request.urlopen", side_effect=urlopen_falso):
            ok = z.apagar_attachment("123", "chave-fake", "ATT00001")

        self.assertTrue(ok)
        self.assertEqual(chamadas[0].get_method(), "GET")
        self.assertEqual(chamadas[1].get_method(), "DELETE")
        self.assertEqual(chamadas[1].get_header("If-unmodified-since-version"), "42")

    def test_status_diferente_de_204_e_falha(self):
        respostas = [
            resposta_falsa(200, json.dumps({"version": 1}).encode()),
            resposta_falsa(409, b""),
        ]
        with mock.patch("urllib.request.urlopen", side_effect=respostas):
            ok = z.apagar_attachment("123", "chave-fake", "ATT00001")
        self.assertFalse(ok)


class TestConfig(unittest.TestCase):
    def test_colecoes_protegidas_vira_int(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = os.path.join(pasta, "configs.json")
            with open(caminho, "w") as arq:
                json.dump({
                    "banco": "~/x.sqlite", "storage": "~/y", "tag_protegida": "lido",
                    "colecoes_protegidas": {"9": "sporobolus"},
                }, arq)
            cfg = z.carregar_config(caminho)
        self.assertEqual(cfg["colecoes_protegidas"], {9: "sporobolus"})
        self.assertTrue(cfg["banco"].startswith(os.path.expanduser("~")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
