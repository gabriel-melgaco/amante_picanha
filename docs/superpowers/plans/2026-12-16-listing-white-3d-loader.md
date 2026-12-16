# Anúncios brancos 3D e loader de imagens — plano

> **Para quem for executar:** use `executing-plans` e siga as tarefas na ordem.

**Goal:** Deixar cards e página de detalhe de anúncios brancos com profundidade 3D e adicionar shimmer de carregamento nas imagens do catálogo.

**Architecture:** `ProductCard` ganha classe `card--listing`, wrapper de mídia e estado derivado da URL da imagem (`loadedSrc`/`failedSrc`). O CSS global aplica a linguagem branca/3D escopada a anúncios e painéis de detalhe, mantendo o catálogo legado escuro.

**Tech Stack:** React 19, Vite 8, Vitest 5, Testing Library, CSS puro.

**Spec:** `docs/superpowers/specs/2026-12-16-listing-white-3d-loader-design.md`

## Global Constraints

- Não alterar API, backend, dados, preços ou regras comerciais.
- Não alterar o shell/header/nav nem o visual escuro do catálogo legado.
- Imagens devem continuar contidas sem overflow horizontal em desktop e mobile.
- Respeitar `prefers-reduced-motion`.

## Review Focus

- Imagem que já está em cache deve remover o shimmer ao disparar `load`.
- Imagem que falha deve virar `Sem foto` sem deixar spinner preso.
- Produto legado (`listing: false`) não deve receber `card--listing` nem ficar claro.
- Hover/transformação 3D não pode causar scroll horizontal nem cobrir informações.

## Task 1: Card branco 3D + loader no ProductCard

**Files:**
- Modify: `web/src/components/ProductCard.jsx`
- Modify: `web/src/styles.css`
- Test: `web/src/components/ListingCatalog.test.jsx`

**Interfaces:**
- Produces: `article.card.card--listing` para `product.listing === true`; `.card-media` envolvendo imagem/fallback; `.card-media__loading` enquanto imagem não carrega.

- [x] **Step 1: Escrever testes falhando** em `ListingCatalog.test.jsx` para classe `card--listing`, shimmer presente antes do `load`, remoção após `load`, e fallback `Sem foto` após `error`; assert de regras CSS branco/3D.
- [x] **Step 2: Rodar `npm test -- --run src/components/ListingCatalog.test.jsx` e ver falhar.**
- [x] **Step 3: Implementar `ProductCard.jsx` e CSS do card branco/3D + shimmer/fallback.**
- [x] **Step 4: Rodar o teste e confirmar verde.**

## Task 2: Painéis brancos 3D no detalhe

**Files:**
- Modify: `web/src/styles.css`
- Test: `web/src/pages/ListingDetail.test.jsx`

**Interfaces:**
- Consumes: classes `.listing-media`, `.listing-info` e `.listing-status*` existentes.

- [x] **Step 1: Adicionar asserts CSS/DOM falhando** para painéis brancos/3D, contraste de texto e imagem com profundidade contida.
- [x] **Step 2: Rodar `npm test -- --run src/pages/ListingDetail.test.jsx` e ver falhar.**
- [x] **Step 3: Estilizar os painéis e controles do detalhe para fundo claro com 3D, preservando contratos.**
- [x] **Step 4: Rodar o teste e confirmar verde.**

## Task 3: Validação e entrega

**Files:**
- Test: suíte completa e validação em navegador.

- [x] **Step 1: Rodar `npm test`, `npm run lint`, `npm run build` e `git diff --check`.**
- [x] **Step 2: Validar em Chrome headless contra API isolada** em desktop e mobile 360/390/412: card branco 3D, detalhe branco 3D, shimmer→imagem, fallback, ausência de overflow horizontal e console sem erros no fluxo catálogo → detalhe → variante → catálogo.
- [x] **Step 3: Commit e push em `develop`.**
