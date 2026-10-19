# zotero-storage — notas para o agente

## Regras que não se negociam

- **Sqlite local é sempre `immutable=1`.** Este script nunca escreve no
  `zotero.sqlite`. Quem libera espaço é a chamada `DELETE` na Web API do
  zotero.org (`apagar_attachment`), nunca uma escrita local.
- **`tags_protegidas` (`configs.json`) nunca é tocado nem redefinido por
  meia-medida.** Hoje é `["lido", "livro", "premiado"]` — o mesmo vocabulário
  protegido do `../zotero-tags`. Item com qualquer uma dessas tags fica fora
  da limpeza, ponto final, mesmo que o PDF seja enorme. Não crie exceção
  hardcoded no `.py` para um item específico (ex: o livro de entomologia,
  `ASK9REKT`) — a tag `livro` já resolve isso de forma geral.
- **Attachment sem item pai (PDF solto, ex: um livro) é tratado como o
  próprio item de referência** — `COALESCE(ia.parentItemID, ia.itemID)` em
  `candidatos()`. Tags e coleções são lidas dele mesmo. Não assuma que todo
  attachment tem `parentItemID`.
- **`--aplicar` exige `ZOTERO_USER_ID` e `ZOTERO_API_KEY` em variável de
  ambiente.** Nunca peça para colocar isso no `configs.json`.
- **A guarda de Zotero aberto usa `pgrep -x zotero-bin`**, não `zotero` —
  mesma lição do `zotero-tags`.

## Por que API e não sqlite direto

Editar `itemAttachments`/`items` direto no sqlite local não avisa o servidor:
o Zotero ainda pensa que o attachment existe, e ou sobrescreve a mudança no
próximo sync ou gera conflito. Apagar pela Web API é o caminho suportado —
equivalente a apagar o anexo no app — e o cliente local só reflete a remoção
no sync seguinte, sem drama.

## Se adicionar uma coleção protegida nova

Só mexer no `colecoes_protegidas` do `pessoal/configs.json` (`collectionID: nome`; sobrepõe o `configs.json`).
Não precisa mexer no `.py`.

@pessoal/CLAUDE.md
