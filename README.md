# zotero-storage

Libera espaço do storage sync gratuito do Zotero (limite de 300MB), apagando o
PDF de itens que ainda não foram lidos. Stdlib pura, sem dependência.

```bash
python3 zotero_storage.py                 # dry-run (padrão): lista os candidatos
python3 zotero_storage.py --aplicar       # apaga de verdade via API do zotero.org
python3 zotero_storage_test.py            # 12 testes
```

## Por que não basta apagar o arquivo em `~/Zotero/storage/`

Apagar só o arquivo local não libera nada na nuvem: o attachment continua
existindo na biblioteca, e no próximo sync o Zotero sobe o PDF de volta. Quem
libera espaço de verdade é apagar o **attachment** pela Web API do
zotero.org — mesmo efeito de apagar o anexo pelo próprio app: o item pai e
todos os metadados (título, DOI, tags, coleções) continuam intactos, só o PDF
some, tanto localmente (no próximo sync) quanto no servidor.

## Critério do candidato

Item com anexo PDF que:
- **não** tem nenhuma das `tags_protegidas` do `configs.json` — hoje `lido`
  (irmã do `n-lido`/`lido` do [`zotero-tags`](../tags)), `livro` (ex:
  *Entomologia Agrícola*, PDF difícil de repor) e `premiado`, e
- **não** está em nenhuma das coleções protegidas (`colecoes_protegidas`) — as
  filas de leitura próxima, ex.: `Para Ler`.

Um PDF solto na biblioteca (sem item bibliográfico pai, caso do
*Entomologia Agrícola*) é tratado como o próprio item de referência: as tags
e coleções checadas são as dele mesmo.

A leitura do banco é sempre em modo `immutable=1` — nunca escreve no sqlite
local, mesmo padrão do [`zotero-relevancia`](../relevancia). O script
nunca decide sozinho: dry-run é o padrão, `--aplicar` é que apaga.

## Pré-requisito do `--aplicar`: API key

A Web API precisa de credenciais, lidas só de variável de ambiente — nunca do
`configs.json` nem hardcoded:

```bash
export ZOTERO_USER_ID=...      # zotero.org/settings/keys mostra o userID
export ZOTERO_API_KEY=...      # gere uma key com permissão de escrita na biblioteca
```

`--aplicar` também aborta se o Zotero estiver aberto (mesma guarda do
`zotero-tags`: processo `zotero-bin` ou `zotero.sqlite-journal` presente) —
evita o app tentar sincronizar no meio da operação.

## O que ele nunca toca

- **O item pai.** Só o attachment PDF é apagado; título, DOI, tags e coleções
  ficam.
- **A lixeira** (`deletedItems`).
- **Item com tag protegida** (`lido`, `livro`, `premiado`) ou em coleção
  protegida — mesmo que o PDF seja grande.
- **O sqlite local.** A remoção do arquivo em `~/Zotero/storage/` acontece
  pelo próprio Zotero, no sync seguinte ao delete pela API.

## configs.json

`storage`: pasta onde ficam os PDFs (`~/Zotero/storage`, usado só para
calcular o tamanho no relatório). `tags_protegidas`: `["lido", "livro",
"premiado"]`. `colecoes_protegidas`: `collectionID -> nome`, as filas que
nunca perdem PDF — vazio no público; as suas vão em `pessoal/configs.json`
(fora do git), que sobrepõe o `configs.json` chave a chave.

