# Produtos: modal com abas e foto na listagem — plano

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trocar os blocos inline de produto/variantes por um modal com abas e mostrar a foto principal à esquerda na listagem.

**Architecture:** `ManagementProducts.jsx` mantém o estado do produto selecionado e continua responsável pelos fluxos de formulário, imagem e variantes. Um novo `ProductEditorModal.jsx` cuida do shell acessível (backdrop, foco, Escape, abas) e recebe os painéis já montados. `ProductVariants` e `ProductImageField` são reutilizados sem mudar suas regras.

**Tech Stack:** React 19, Vitest/Testing Library (jsdom), CSS existente.

**Spec:** `docs/superpowers/specs/2026-12-14-products-admin-modal-design.md`

## Global Constraints

- Não alterar backend, API, catálogo público, checkout ou regras de preço/estoque/imagem.
- Preservar recuperação de imagem/estoque, tokens/epochs e respostas atrasadas.
- Reutilizar `ProductImageField`, `ProductVariants`, `StockMovementDialog`, `FormField`, `AuthAlert`.
- Modal acessível: `role="dialog"`, `aria-modal`, `aria-labelledby`, `role="tablist"/"tab"/"tabpanel"`, foco inicial e retorno de foco; Escape/clique fora bloqueados quando o formulário de produto está salvando.
- Escape quando o diálogo de estoque está aberto deve fechar apenas o estoque.

## Review Focus

- Produto sem imagem na listagem mostra fallback sem quebrar o layout.
- Produto novo não oferece aba de variantes antes de existir.
- Troca de aba preserva rascunho do formulário de produto.
- Fechar/reabrir modal durante upload de imagem não aplica resposta atrasada em outro produto (comportamento existente preservado).
- Modal aninhado de estoque mantém rolagem bloqueada e Escape isolado.

---

### Task 1: Shell do modal + listagem com foto

**Files:**
- Create: `web/src/components/ProductEditorModal.jsx`
- Modify: `web/src/pages/ManagementProducts.jsx`
- Modify: `web/src/styles.css`
- Test: `web/src/pages/ManagementProducts.test.jsx`

**Interfaces:**
- `ProductEditorModal({ title, eyebrow, tab, onTab, showVariantsTab, onClose, closeDisabled, alert, productPanel, variantsPanel })`
- `onClose()` só é chamado se `closeDisabled` for falso; `onTab('product' | 'variants')`.

- [ ] **Step 1: Write failing tests in `ManagementProducts.test.jsx`**
  - listagem renderiza miniatura à esquerda quando `product.image` existe e “Sem foto” quando `null`;
  - “Novo produto” e “Editar” abrem `role="dialog"` (não mais formulário inline);
  - abas “Produto” e “Variantes” aparecem só em produto existente;
  - “Variantes” da tabela abre o modal já na aba Variantes;
  - trocar para Produto preserva rascunho do nome;
  - Escape, botão “Fechar” e clique no backdrop fecham quando não pendente; Escape não fecha durante save pendente;
  - salvar produto fecha modal e atualiza a lista.
- [ ] **Step 2: Run `npx vitest run src/pages/ManagementProducts.test.jsx` and verify failure.**
- [ ] **Step 3: Implement `ProductEditorModal.jsx`, modal state/tabs in `ManagementProducts.jsx`, list thumbnail markup, and CSS.**
- [ ] **Step 4: Run focused test file and verify product create/edit/modal tests pass.**

### Task 2: Variantes, imagem e diálogos aninhados dentro do modal

**Files:**
- Modify: `web/src/pages/ManagementProducts.jsx`
- Modify: `web/src/components/StockMovementDialog.jsx` (manter `dialog-open` quando `ProductEditorModal` ainda estiver aberto)
- Modify: `web/src/styles.css`
- Test: `web/src/pages/ManagementProducts.test.jsx`

**Interfaces:**
- Consumes `ProductEditorModal` do Task 1.
- Aba Variantes renderiza `ProductVariants` com `selected` carregado por `fetchProduct`, mantendo `onChanged`, `refreshProduct` e `onMessage`.

- [ ] **Step 1: Adapt/add failing tests for modal Variants tab**
  - abrir “Variantes” carrega detalhe e mostra saldo, preço, imagem e formulário de variante;
  - abrir estoque dentro da aba abre o diálogo de estoque; Escape fecha só o estoque; fechar modal depois funciona;
  - imagem do produto na aba Produto continua com upload/recuperação; imagem de variante continua na aba Variantes;
  - estado vazio de variantes e erro/retry de carregamento do detalhe aparecem dentro do modal.
- [ ] **Step 2: Run focused tests and verify failure.**
- [ ] **Step 3: Wire detail loading/error/ready panels inside modal tabs; show modal-local alert; adjust nested dialog Escape/body scroll behavior.**
- [ ] **Step 4: Run focused tests and fix remaining modal queries while preserving all behavioral assertions.**

### Task 3: Verificação final e entrega

- [ ] **Step 1: Run `npm test`, `npm run lint`, `npm run build` in `web/`.**
- [ ] **Step 2: Confirm `git diff --check` and inspect focused diff.**
- [ ] **Step 3: Commit all files (spec, plan, code, tests) and `git push origin develop`.**

## Self-review

- Spec coverage: listagem/foto, modal com abas, produto novo, troca de aba, fechar/Escape/backdrop, alertas no modal, variantes/imagem/estoque e testes estão nas Tasks 1–3.
- Interfaces: `ProductEditorModal` definido no Task 1 e consumido no Task 2; nenhum backend alterado.
- Review Focus: cada risco listado tem teste na Task 1 ou Task 2.
