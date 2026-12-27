# Anúncios e kits: ações em massa e ícones nas abas — plano

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Permitir ações em massa na página de Anúncios (anúncios individuais e kits) e adicionar ícones nas abas de tipo.

**Architecture:** Um helper puro define as cinco ações em massa, a elegibilidade por situação e o texto do resumo. As páginas `ManagementListings.jsx` e `KitManagement.jsx` reutilizam o padrão de seleção da página de Produtos e chamam os endpoints de ação existentes item a item, com um `operation_id` novo por item. Os ícones são SVG inline nas duas abas.

**Tech Stack:** React 19, Vitest + Testing Library, CSS existente; sem mudanças no backend.

**Spec:** `docs/superpowers/specs/2026-12-27-listings-kits-bulk-actions-design.md`

## Global Constraints

- Não alterar backend, endpoints ou dependências.
- Ações em massa exatamente: `publish` (Publicar), `pause` (Pausar), `resume` (Retomar), `republish` (Publicar novamente) e `end` (Encerrar). Sem exclusão em massa.
- Elegibilidade: publicar = `draft`; pausar = `scheduled`/`published`; retomar = `paused`; publicar novamente = `ended`; encerrar = `scheduled`/`published`/`paused`.
- Seleção vale só para a página atual e é limpa ao mudar página, busca, aba de situação, tipo de anúncio ou após qualquer ação em lote.
- Ações em massa ficam bloqueadas com editor aberto ou operação pendente do administrador (`pendingOperation`/`pendingKit`).
- Resposta incerta não é reenviada automaticamente e conta como falha.
- Um `operation_id` novo por item; chamadas sequenciais.
- Ícones SVG inline com `aria-hidden="true"` e `focusable="false"`, sem mudar o nome acessível das abas.
- Textos em português no padrão existente (`anúncio(s)`, `kit(s)`).

## Review Focus

- Clicar numa ação sem item elegível (ex.: só publicados + Publicar): botão desabilitado e nenhum POST enviado (Tasks 3 e 4).
- Falha incerta no meio do lote: itens seguintes continuam, resumo informa falha parcial, sem retry automático (Tasks 3 e 4).
- Seleção não vaza entre página, aba de situação, busca ou troca de tipo de anúncio (Tasks 2, 3 e 4).
- Operação pendente carregada do localStorage ou editor aberto bloqueia a seleção em massa (Tasks 3 e 4).
- Nomes acessíveis das abas continuam exatos com os ícones presentes (Task 2).

---

### Task 1: Helper de ações em massa, elegibilidade e resumo

**Files:**
- Create: `web/src/lib/listingBulkActions.js`
- Test: `web/src/lib/listingBulkActions.test.js`

**Interfaces:**
- Produces:
  - `BULK_ACTIONS: Array<{ action: string, label: string, done: string }>`
  - `eligibleForBulkAction(action: string, state: string) -> boolean`
  - `bulkActionSummary({ action, done, failed, skipped, noun }) -> string`

- [ ] **Step 1: Write the failing test**

`web/src/lib/listingBulkActions.test.js`:

```js
import { describe, expect, it } from 'vitest'
import {
  BULK_ACTIONS,
  bulkActionSummary,
  eligibleForBulkAction,
} from './listingBulkActions.js'

describe('listingBulkActions', () => {
  it('defines the five actions and their eligible states', () => {
    expect(BULK_ACTIONS.map(item => item.action)).toEqual([
      'publish', 'pause', 'resume', 'republish', 'end',
    ])
    expect(eligibleForBulkAction('publish', 'draft')).toBe(true)
    expect(eligibleForBulkAction('publish', 'published')).toBe(false)
    expect(eligibleForBulkAction('pause', 'scheduled')).toBe(true)
    expect(eligibleForBulkAction('pause', 'published')).toBe(true)
    expect(eligibleForBulkAction('pause', 'paused')).toBe(false)
    expect(eligibleForBulkAction('resume', 'paused')).toBe(true)
    expect(eligibleForBulkAction('resume', 'draft')).toBe(false)
    expect(eligibleForBulkAction('republish', 'ended')).toBe(true)
    expect(eligibleForBulkAction('republish', 'paused')).toBe(false)
    expect(eligibleForBulkAction('end', 'scheduled')).toBe(true)
    expect(eligibleForBulkAction('end', 'published')).toBe(true)
    expect(eligibleForBulkAction('end', 'paused')).toBe(true)
    expect(eligibleForBulkAction('end', 'draft')).toBe(false)
    expect(eligibleForBulkAction('unknown', 'draft')).toBe(false)
  })

  it('builds success, skipped and partial-failure summaries', () => {
    expect(bulkActionSummary({
      action: 'publish', done: 2, failed: 0, skipped: 0,
      noun: 'anúncio(s)',
    })).toBe('2 anúncio(s) publicado(s).')
    expect(bulkActionSummary({
      action: 'republish', done: 1, failed: 0, skipped: 1,
      noun: 'kit(s)',
    })).toBe(
      '1 kit(s) publicado(s) novamente; 1 ignorado(s) por situação incompatível.',
    )
    expect(bulkActionSummary({
      action: 'pause', done: 1, failed: 1, skipped: 2, noun: 'kit(s)',
    })).toBe(
      '1 kit(s) pausado(s); 1 falharam; 2 ignorado(s) por situação incompatível. '
      + 'Confira a lista antes de tentar de novo.',
    )
    expect(bulkActionSummary({
      action: 'end', done: 0, failed: 2, skipped: 0, noun: 'anúncio(s)',
    })).toBe(
      '0 anúncio(s) encerrado(s); 2 falharam. '
      + 'Confira a lista antes de tentar de novo.',
    )
  })
})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd web && npm test -- --run src/lib/listingBulkActions.test.js`
Expected: FAIL with module not found for `listingBulkActions.js`.

- [ ] **Step 3: Implement `web/src/lib/listingBulkActions.js`**

`BULK_ACTIONS` com os cinco itens acima; `done`: `publicado(s)`, `pausado(s)`, `retomado(s)`, `publicado(s) novamente`, `encerrado(s)`. `eligibleForBulkAction` consulta a tabela de estados do Global Constraints e devolve `false` para ação desconhecida. `bulkActionSummary` sempre inclui `${done} ${noun} ${doneLabel}`, acrescenta `${failed} falharam` quando `failed > 0` e `${skipped} ignorado(s) por situação incompatível` quando `skipped > 0`, junta com `; `, termina com `.` e acrescenta ` Confira a lista antes de tentar de novo.` quando `failed > 0`.

- [ ] **Step 4: Run test to verify it passes**

Run: `cd web && npm test -- --run src/lib/listingBulkActions.test.js`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add web/src/lib/listingBulkActions.js web/src/lib/listingBulkActions.test.js
git commit -m "Adiciona regras de ações em massa de anúncios e kits"
```

---

### Task 2: Ícones nas abas de tipo

**Files:**
- Modify: `web/src/pages/ManagementListings.jsx` (tipo de troca `typeSwitch` e ícones)
- Modify: `web/src/styles.css` (`.listing-type-switch`)
- Test: `web/src/pages/ManagementListingsKits.test.jsx`

**Interfaces:**
- Consumes: nenhuma.
- Produces: `typeSwitch` com dois botões `role="tab"` contendo ícones inline.

- [ ] **Step 1: Write the failing test**

No teste `switches to kit management without changing the single listing tabs` de `ManagementListingsKits.test.jsx`, antes de clicar em `Kits`, buscar as abas por papel/nome e verificar:

```js
const individualTab = screen.getByRole('tab', { name: 'Anúncios individuais' })
const kitsTab = screen.getByRole('tab', { name: 'Kits' })
for (const tab of [individualTab, kitsTab]) {
  const icon = tab.querySelector('svg')
  expect(icon).not.toBeNull()
  expect(icon).toHaveAttribute('aria-hidden', 'true')
  expect(icon).toHaveAttribute('focusable', 'false')
}
expect(individualTab.querySelector('svg').innerHTML)
  .not.toBe(kitsTab.querySelector('svg').innerHTML)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd web && npm test -- --run src/pages/ManagementListingsKits.test.jsx`
Expected: FAIL porque `querySelector('svg')` é `null`.

- [ ] **Step 3: Implement the icons and styles**

Em `ManagementListings.jsx`, criar dois componentes locais com SVG `width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"` e `aria-hidden="true" focusable="false"`:
- etiqueta para Anúncios individuais: `<path d="M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8Z" /><circle cx="7.5" cy="7.5" r="1.5" />`
- caixa para Kits: `<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Z" /><path d="m4.3 7.6 7.7 4.3 7.7-4.3" /><path d="M12 12v9" />`

Inserir cada ícone como primeiro filho do respectivo botão do `typeSwitch`, antes do texto, mantendo os nomes `Anúncios individuais` e `Kits`. Em `styles.css`, adicionar `display:inline-flex;align-items:center;gap:.45rem` à regra `.listing-type-switch button` e criar `.listing-type-switch svg{flex:none}` e `.listing-type-switch button[aria-selected='true'] svg{color:var(--accent)}`.

- [ ] **Step 4: Run test to verify it passes**

Run: `cd web && npm test -- --run src/pages/ManagementListingsKits.test.jsx`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add web/src/pages/ManagementListings.jsx web/src/styles.css web/src/pages/ManagementListingsKits.test.jsx
git commit -m "Adiciona ícones às abas de anúncios individuais e kits"
```

---

### Task 3: Ações em massa em anúncios individuais

**Files:**
- Modify: `web/src/pages/ManagementListings.jsx`
- Test: `web/src/pages/ManagementListings.test.jsx`
- Test: `web/src/pages/ManagementListingsKits.test.jsx`

**Interfaces:**
- Consumes: `BULK_ACTIONS`, `eligibleForBulkAction`, `bulkActionSummary` de `../lib/listingBulkActions.js`; `runListingAction` de `../api/managementListings.js`; `newOperationId` de `../api/managementProducts.js`.
- Produces: UI de seleção e ações em massa na tabela de anúncios individuais.

- [ ] **Step 1: Write the failing tests**

Em `ManagementListings.test.jsx`, adicionar testes usando `summary({ id, state, slug, product: { ...summary().product, id, name } })` para nomes únicos:

```js
it('selects listings and publishes only eligible drafts with fresh operation ids', async () => {
  const user = userEvent.setup()
  const draftA = summary({ id: 11, state: 'draft', slug: 'a', product: { ...summary().product, id: 11, name: 'Faca A' } })
  const publishedB = summary({ id: 12, state: 'published', slug: 'b', product: { ...summary().product, id: 12, name: 'Faca B' } })
  const draftC = summary({ id: 13, state: 'draft', slug: 'c', product: { ...summary().product, id: 13, name: 'Faca C' } })
  fetchListings.mockResolvedValue(page([draftA, publishedB, draftC]))
  newOperationId.mockReturnValueOnce('op-1').mockReturnValueOnce('op-2')
  render(<ManagementListings />)
  await user.click(await screen.findByRole('checkbox', { name: 'Selecionar Faca A' }))
  await user.click(screen.getByRole('checkbox', { name: 'Selecionar Faca B' }))
  await user.click(screen.getByRole('checkbox', { name: 'Selecionar Faca C' }))
  expect(screen.getByText('3 selecionado(s)')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Publicar' }))
  await waitFor(() => expect(runListingAction).toHaveBeenCalledTimes(2))
  expect(runListingAction.mock.calls).toEqual([
    [11, 'publish', { operationId: 'op-1' }],
    [13, 'publish', { operationId: 'op-2' }],
  ])
  expect(await screen.findByText(
    '2 anúncio(s) publicado(s); 1 ignorado(s) por situação incompatível.',
  )).toBeInTheDocument()
  expect(fetchListings).toHaveBeenCalledTimes(2)
  expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()
  expect(screen.getByRole('checkbox', { name: 'Selecionar Faca A' })).not.toBeChecked()
})
```

Adicionar também:
- `disables actions without eligible rows and supports select all / clear`: com publicados e rascunhos, selecionar só o publicado deixa `Publicar`, `Retomar` e `Publicar novamente` desabilitados e `Pausar`/`Encerrar` habilitados; `Selecionar todos desta página` seleciona todos (`2 selecionado(s)`) e `Limpar seleção` zera a contagem.
- `reports partial failure without retrying uncertain items`: dois rascunhos, `runListingAction` resolve `ok` para o primeiro e `{ kind: 'uncertain', status: 0 }` para o segundo; selecionar todos, clicar `Publicar`; esperar duas chamadas, alerta de erro com `1 anúncio(s) publicado(s); 1 falharam. Confira a lista antes de tentar de novo.`, `fetchListings` chamado 2 vezes e seleção limpa.
- `clears selection on page, search and situation tab changes`: selecionar item, clicar `Próxima` (mock página 2), voltar e verificar contagem zerada; repetir selecionando, enviar busca e trocar aba `Rascunhos`, verificando a contagem zerada a cada mudança.
- `blocks bulk selection with a pending operation`: gravar `pendingStorageKey(1)` com `{ operationId: OPERATION, mode: 'action', action: 'publish', listingId: 1, form: { product: 1 } }`, renderizar e verificar que `Selecionar Faca Heineken` e `Selecionar todos desta página` estão desabilitados.
- `blocks bulk selection while the editor is open`: `fetchListing` devolve `detail()`, abrir `Editar` e verificar que o checkbox da linha fica desabilitado.

Em `ManagementListingsKits.test.jsx`, adicionar `clears listing selection when switching to kits and back`: com um anúncio carregado, marcar o checkbox da linha, trocar para `Kits` e voltar para `Anúncios individuais`; verificar que a contagem de selecionados não aparece e o checkbox continua desmarcado.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd web && npm test -- --run src/pages/ManagementListings.test.jsx src/pages/ManagementListingsKits.test.jsx`
Expected: FAIL (checkboxes/bulk bar inexistentes).

- [ ] **Step 3: Implement bulk actions in `ManagementListings.jsx`**

Estado: `selectedIds` (`Set`), `bulkPending`, `bulkAlert`; `bulkBlocked = bulkPending || Boolean(editor) || Boolean(pendingOperation)`; `selectedItems = listings.filter(item => selectedIds.has(item.id))`; `allOnPageSelected = listings.length > 0 && listings.every(item => selectedIds.has(item.id))`.

Handlers: `toggleSelected(id)`, `toggleAllOnPage()`, `clearSelection()`, `changePage(next)` (limpa seleção e `setPage`), `selectCatalogMode(mode)` (ignora mesmo modo, limpa seleção e troca modo). `search`, `clearSearch`, `selectGroup` e `reload` limpam `selectedIds`; o passo de voltar página no efeito de fetch também limpa. `runBulkAction(action)` assíncrono: guarda se `bulkBlocked`/sem seleção; separa `eligible` por `eligibleForBulkAction(action, item.state)` e `skipped`; se nenhum elegível retorna; ativa `bulkPending`, limpa `bulkAlert`, percorre elegíveis em ordem chamando `runListingAction(item.id, action, { operationId: newOperationId() })` com `try/catch` virando `{ kind: 'uncertain', status: 0 }`, conta `done`/`failed`, guarda `mounted.current`; ao final desativa `bulkPending`, limpa seleção, chama `reload()` e define `bulkAlert` com `tone: failed ? 'error' : 'success'` e `bulkActionSummary({ action, done, failed, skipped, noun: 'anúncio(s)' })`.

Renderização: renderizar `{bulkAlert && <AuthAlert tone={bulkAlert.tone}>{bulkAlert.text}</AuthAlert>}` após o alerta de operação pendente. Antes de `.product-table`, quando `status === 'ready' && listings.length > 0`, renderizar `.product-bulk` com `role="group"` e `aria-label="Seleção de anúncios"`, checkbox `Selecionar todos desta página` (desabilitado por `bulkBlocked`, `checked={allOnPageSelected}`), e quando `selectedItems.length > 0`: `<span aria-live="polite">{selectedItems.length} selecionado(s)</span>`, `.product-bulk__actions` com um botão `account-secondary` por `BULK_ACTIONS` (desabilitado se `bulkBlocked` ou sem item selecionado elegível) e `Limpar seleção`. Em cada linha, inserir `<input className="product-select" type="checkbox" aria-label={`Selecionar ${listing.product.name}`} checked={selectedIds.has(listing.id)} onChange={() => toggleSelected(listing.id)} disabled={bulkBlocked} />` como primeiro filho de `.product-identity`. Usar `selectCatalogMode` nos botões do `typeSwitch`, desabilitar `Novo anúncio` e `Editar` com `bulkPending`, e o paginador com `bulkPending`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd web && npm test -- --run src/pages/ManagementListings.test.jsx src/pages/ManagementListingsKits.test.jsx`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add web/src/pages/ManagementListings.jsx web/src/pages/ManagementListings.test.jsx web/src/pages/ManagementListingsKits.test.jsx
git commit -m "Adiciona ações em massa aos anúncios individuais"
```

---

### Task 4: Ações em massa em kits

**Files:**
- Modify: `web/src/pages/KitManagement.jsx`
- Test: `web/src/pages/KitManagement.test.jsx`

**Interfaces:**
- Consumes: mesmo helper da Task 1; `runKitAction` de `../api/managementKits.js`; `newOperationId` de `../api/managementProducts.js`.
- Produces: UI de seleção e ações em massa na tabela de kits.

- [ ] **Step 1: Write the failing tests**

Em `KitManagement.test.jsx`, estender o helper `page(items = [], overrides = {})` para aceitar `page`/`pages`/`count` sobrescritos (`return { kind: 'ok', status: 200, kits: items, count: items.length, page: 1, pages: items.length ? 1 : 0, ...overrides }`) e adicionar testes com kits de ids/títulos únicos (ex.: `{ ...kit, id: 6, slug: 'kit-b', title: 'Kit B', state: 'published', editable: false }`):

```js
it('selects kits and pauses only eligible ones with fresh operation ids', async () => {
  const user = userEvent.setup()
  const published = { ...kit, id: 6, slug: 'kit-b', title: 'Kit Publicado', state: 'published', editable: false }
  fetchKits.mockResolvedValue(page([kit, published]))
  newOperationId.mockReturnValueOnce('op-1')
  render(<KitManagement userId={1} />)
  await user.click(await screen.findByRole('checkbox', { name: 'Selecionar Kit Churrasco' }))
  await user.click(screen.getByRole('checkbox', { name: 'Selecionar Kit Publicado' }))
  await user.click(screen.getByRole('button', { name: 'Pausar' }))
  await waitFor(() => expect(runKitAction).toHaveBeenCalledTimes(1))
  expect(runKitAction).toHaveBeenCalledWith(6, 'pause', { operationId: 'op-1' })
  expect(await screen.findByText(
    '1 kit(s) pausado(s); 1 ignorado(s) por situação incompatível.',
  )).toBeInTheDocument()
  expect(fetchKits).toHaveBeenCalledTimes(2)
  expect(screen.queryByText(/selecionado\(s\)/)).not.toBeInTheDocument()
})
```

Adicionar também:
- `disables actions without eligible rows and supports select all / clear`: kit rascunho selecionado deixa `Pausar`, `Retomar`, `Publicar novamente` e `Encerrar` desabilitados e `Publicar` habilitado; `Selecionar todos desta página` e `Limpar seleção` funcionam.
- `reports partial failure without retrying uncertain items`: dois kits publicados; `runKitAction` resolve `ok` no primeiro e `{ kind: 'uncertain', status: 0 }` no segundo; selecionar todos, clicar `Pausar`; alerta de erro com `1 kit(s) pausado(s); 1 falharam. Confira a lista antes de tentar de novo.` e duas chamadas apenas.
- `clears kit selection on page, search and situation tab changes`: análogo ao teste de anúncios individuais.
- `blocks bulk selection with a pending kit operation`: gravar `kitPendingKey(1)` com `{ operationId: OPERATION, mode: 'update', kitId: 5, baseVersion: 0, payload: {}, form: {} }`; renderizar e verificar checkbox da linha e `Selecionar todos desta página` desabilitados.
- `blocks bulk selection while the kit editor is open`: abrir `Editar` e verificar checkbox da linha desabilitado.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd web && npm test -- --run src/pages/KitManagement.test.jsx`
Expected: FAIL (checkboxes/bulk bar inexistentes).

- [ ] **Step 3: Implement bulk actions in `KitManagement.jsx`**

Repetir o padrão da Task 3 com `kits`, `runKitAction`, `noun: 'kit(s)'`, `aria-label="Seleção de kits"`, checkbox de linha `aria-label={`Selecionar ${kit.title}`}`, `bulkBlocked = bulkPending || Boolean(editor) || Boolean(pendingKit)`. Limpar seleção em `search`, `selectGroup`, `changePage`, `reload`, no passo de voltar página do efeito e no `useEffect` de troca de `userId` (junto com limpar `bulkAlert`). Desabilitar `Novo kit`, `Editar` e paginador com `bulkPending`. Renderizar `bulkAlert` com `AuthAlert` depois do alerta de kit pendente. Antes de `.product-table`, renderizar a barra `.product-bulk` quando `status === 'ready' && kits.length > 0`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd web && npm test -- --run src/pages/KitManagement.test.jsx src/pages/ManagementListingsKits.test.jsx`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add web/src/pages/KitManagement.jsx web/src/pages/KitManagement.test.jsx
git commit -m "Adiciona ações em massa aos kits"
```

---

### Task 5: Verificação completa

**Files:**
- Nenhum arquivo novo; verificar o repositório.

- [ ] **Step 1: Run full web tests, lint and build**

Run: `cd web && npm test && npm run lint && npm run build`
Expected: todos os testes passam; lint termina sem erros (warnings existentes permitidos); build conclui com sucesso.

- [ ] **Step 2: Confirm no backend changes and clean expected tree**

Run: `git status --short && git diff --stat 44a930f..HEAD`
Expected: apenas arquivos em `web/` e `docs/superpowers/` alterados; nenhum arquivo em `api/`; árvore limpa após os commits.

- [ ] **Step 3: Review final diff**

Run: `git log --oneline 44a930f..HEAD`
Expected: commits de spec, plano, helper, ícones, anúncios individuais e kits nesta ordem.
