#!/usr/bin/env python3
"""Libera espaco do storage sync gratuito do Zotero (limite de 300MB).

Apagar so o arquivo local em ~/Zotero/storage/<key>/ nao adianta: no proximo
sync o Zotero sobe o PDF de volta, porque o attachment ainda existe na
biblioteca. Quem libera espaco de verdade e apagar o ATTACHMENT pela API do
zotero.org (o item pai e os metadados ficam intactos) — e o mesmo efeito de
apagar o anexo pelo proprio app.

Candidato a perder o PDF: item com anexo PDF, sem a tag manual "lido", fora
das colecoes protegidas do configs.json (as suas ficam em pessoal/configs.json,
que sobrepoe o publico chave a chave). O criterio nunca mexe no sqlite local — a leitura e
sempre em modo immutable, igual ao zotero-relevancia.

Uso:
    python3 zotero_storage.py                 # dry-run (padrao)
    python3 zotero_storage.py --aplicar        # precisa de ZOTERO_USER_ID e ZOTERO_API_KEY
"""

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

DIR_SCRIPT = os.path.dirname(os.path.abspath(__file__))
CONFIGS_PADRAO = os.path.join(DIR_SCRIPT, "configs.json")
API_BASE = "https://api.zotero.org"


# --------------------------------------------------------------------------
# Guardas e infraestrutura
# --------------------------------------------------------------------------

def zotero_rodando(banco):
    """Copia da guarda do zotero-tags: o processo chama-se
    zotero-bin, e -x casa o nome exato (com -f o proprio pgrep daria falso
    positivo)."""
    if os.path.exists(banco + "-journal"):
        return "existe %s-journal (Zotero aberto ou fechado sujo)" % banco
    try:
        achou = subprocess.run(
            ["pgrep", "-x", "zotero-bin"], capture_output=True
        ).returncode == 0
    except FileNotFoundError:
        achou = False
    if achou:
        return "processo zotero-bin em execucao"
    return None


def carregar_config(caminho):
    with open(caminho) as arq:
        cfg = json.load(arq)
    pessoal = os.path.join(os.path.dirname(caminho), "pessoal", "configs.json")
    if os.path.exists(pessoal):
        with open(pessoal) as arq:
            cfg.update(json.load(arq))
    for chave in ("banco", "storage"):
        cfg[chave] = os.path.expanduser(cfg[chave])
    cfg["colecoes_protegidas"] = {int(k): v for k, v in cfg["colecoes_protegidas"].items()}
    return cfg


def conectar(banco):
    """Leitura sempre em modo immutable: nunca escreve no sqlite local, nao
    trava mesmo com o Zotero aberto. Mesmo padrao do zotero-relevancia."""
    uri = "file:%s?immutable=1" % urllib.parse.quote(banco)
    return sqlite3.connect(uri, uri=True)


# --------------------------------------------------------------------------
# Leitura do banco
# --------------------------------------------------------------------------

def titulo(con, item_id):
    linha = con.execute(
        """SELECT v.value FROM itemData d JOIN itemDataValues v ON v.valueID = d.valueID
           WHERE d.itemID = ? AND d.fieldID = (SELECT fieldID FROM fields WHERE fieldName = 'title')""",
        (item_id,),
    ).fetchone()
    return linha[0] if linha else ""


def colecoes_do_item(con, item_id):
    return {cid for (cid,) in con.execute(
        "SELECT collectionID FROM collectionItems WHERE itemID = ?", (item_id,)
    )}


def candidatos(con, cfg):
    """Attachments PDF de itens vivos, sem tag protegida, fora de qualquer
    colecao protegida. Um attachment sem item pai (PDF solto na biblioteca,
    ex: um livro) e o proprio item de referencia: suas tags e colecoes sao as
    dele mesmo, via COALESCE. Devolve lista de dicts, ordenada por titulo."""
    protegidas = set(cfg["colecoes_protegidas"])
    marcador = ",".join("?" * len(cfg["tags_protegidas"]))
    linhas = con.execute(
        """SELECT ia.itemID, it.key, ia.path, COALESCE(ia.parentItemID, ia.itemID) AS ref_id
           FROM itemAttachments ia
           JOIN items it ON it.itemID = ia.itemID
           WHERE ia.contentType = 'application/pdf'
             AND COALESCE(ia.parentItemID, ia.itemID) NOT IN (SELECT itemID FROM deletedItems)
             AND COALESCE(ia.parentItemID, ia.itemID) NOT IN (
                 SELECT it2.itemID FROM itemTags it2 JOIN tags t ON t.tagID = it2.tagID
                 WHERE t.name IN (%s)
             )""" % marcador,
        cfg["tags_protegidas"],
    ).fetchall()

    achados = []
    for att_id, att_key, path, ref_id in linhas:
        if colecoes_do_item(con, ref_id) & protegidas:
            continue
        nome_arquivo = path.split(":", 1)[1] if path and ":" in path else path
        caminho_disco = os.path.join(cfg["storage"], att_key, nome_arquivo or "")
        tamanho = os.path.getsize(caminho_disco) if os.path.exists(caminho_disco) else 0
        achados.append({
            "att_id": att_id,
            "att_key": att_key,
            "ref_id": ref_id,
            "titulo": titulo(con, ref_id) or nome_arquivo,
            "arquivo": caminho_disco,
            "tamanho": tamanho,
        })
    achados.sort(key=lambda c: c["titulo"])
    return achados


# --------------------------------------------------------------------------
# Web API do zotero.org — quem realmente libera espaco na nuvem
# --------------------------------------------------------------------------

def chamada_api(metodo, caminho, user_id, api_key, headers_extra=None):
    req = urllib.request.Request(
        API_BASE + "/users/%s%s" % (user_id, caminho),
        method=metodo,
        headers=dict({"Zotero-API-Key": api_key}, **(headers_extra or {})),
    )
    with urllib.request.urlopen(req) as resp:
        corpo = resp.read()
        return resp.status, (json.loads(corpo) if corpo else None)


def versao_do_item(user_id, api_key, att_key):
    _, corpo = chamada_api("GET", "/items/%s" % att_key, user_id, api_key)
    return corpo["version"]


def apagar_attachment(user_id, api_key, att_key):
    """Apaga so o attachment (mantendo o item pai) — equivalente a apagar o
    anexo pelo proprio app. If-Unmodified-Since-Version evita sobrescrever
    uma mudanca concorrente."""
    versao = versao_do_item(user_id, api_key, att_key)
    status, _ = chamada_api(
        "DELETE", "/items/%s" % att_key, user_id, api_key,
        {"If-Unmodified-Since-Version": str(versao)},
    )
    return status == 204


# --------------------------------------------------------------------------

def formatar_mb(bytes_):
    return "%.1fMB" % (bytes_ / 1024 / 1024)


def main():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--configs", default=CONFIGS_PADRAO)
    p.add_argument("--banco", default=None, help="sobrepoe o banco do configs.json")
    p.add_argument("--aplicar", action="store_true",
                   help="apaga de verdade via API do zotero.org (sem isso, so lista)")
    args = p.parse_args()

    cfg = carregar_config(args.configs)
    banco = os.path.expanduser(args.banco) if args.banco else cfg["banco"]
    if not os.path.exists(banco):
        sys.exit("banco nao encontrado: %s" % banco)

    user_id = os.environ.get("ZOTERO_USER_ID")
    api_key = os.environ.get("ZOTERO_API_KEY")
    if args.aplicar and not (user_id and api_key):
        sys.exit("ABORTADO: defina ZOTERO_USER_ID e ZOTERO_API_KEY (zotero.org/settings/keys)")

    if args.aplicar:
        motivo = zotero_rodando(banco)
        if motivo:
            sys.exit("ABORTADO: feche o Zotero antes de aplicar — %s" % motivo)

    con = conectar(banco)
    try:
        achados = candidatos(con, cfg)
    finally:
        con.close()

    if not achados:
        print("Nada a liberar: todo PDF fora das colecoes protegidas ja esta com a tag 'lido'.")
        return 0

    total = sum(c["tamanho"] for c in achados)
    print("%d PDFs candidatos, %s no total:\n" % (len(achados), formatar_mb(total)))
    for c in achados:
        print("  %-60.60s %8s" % (c["titulo"], formatar_mb(c["tamanho"])))

    if not args.aplicar:
        print("\n[dry-run] nada foi apagado. Rode com --aplicar para valer.")
        return 0

    print()
    liberado, falhas = 0, []
    for c in achados:
        try:
            if apagar_attachment(user_id, api_key, c["att_key"]):
                print("  apagado: %s" % c["titulo"][:60])
                liberado += c["tamanho"]
            else:
                falhas.append(c)
        except urllib.error.HTTPError as e:
            print("  FALHOU (%s): %s" % (e.code, c["titulo"][:60]))
            falhas.append(c)

    print("\n%d attachments apagados, %s liberados." % (len(achados) - len(falhas), formatar_mb(liberado)))
    if falhas:
        print("%d falharam — confira e rode de novo." % len(falhas))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
