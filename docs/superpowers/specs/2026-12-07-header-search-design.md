# Design: Busca sutil no header com salto até o carrossel do produto

Data: 2026-12-07 · Tamanho: mudança pequena

## Intenção e por quê

A home tem 3 carrosséis (`Collection`s por categoria, um produto visível por vez). Achar um produto hoje exige navegar seção por seção. Um campo de busca sutil no header encaminha direto ao produto: rola até a seção da categoria e avança o carrossel até o item exato.

## Metas

- Input discreto no `Nav` (entre links e carrinho), com envio no Enter; cresce sutilmente no foco.
- Match no `name` do produto, ignorando caixa e acentos ("bone" acha "Boné"). Aceita também "facas"/"tábuas"/"diversos" (título da categoria) para pular só à seção.
- Hit: `scrollIntoView` suave na seção + carrossel avança ao índice do produto. Sem match: mensagem sutil inline no nav.
- Lógica de match numa função pura testável (padrão vitest do repo).

## Não-metas

- Autosuggest/dropdown de resultados.
- Highlight visual do produto encontrado além de posicioná-lo no carrossel.
- Filtrar carrosséis.

## Abordagens

1. **Escolhida:** função pura `searchProducts(products, query)` → `{ slug, productSlug? } | null`; `App` mantém o estado da busca e passa o resultado ao `Nav` (feedback de miss) e ao `Catalog` → `Collection` (salto). Reaproveita o fluxo de props existente App → Catalog → Collection.
2. Descartada: busca só por categoria — só conhece 3 palavras; "heineken" daria "não encontrado".
3. Descartada: filtrar carrosséis — pesado, bagunça o layout 1-produto-por-vez e é "filtrar", não "encaminhar".

## Decisões do builder

- Normalização: lowercase + `String.normalize('NFD')` removendo diacríticos.
- Prioridade: match de nome de produto (primeiro da lista) antes de match de categoria.
- Busca repetida idêntica re-dispara o salto (estado sempre em objeto novo).
- Produtos vazios/carregando → sem match → mensagem sutil.
