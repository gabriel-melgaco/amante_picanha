# Página de checkout e carrinho de anúncios reais — plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Evoluir o pré-checkout para uma página `/checkout` que mostra itens reais do carrinho (anúncios com variante e kits), dados/endereço revisados, blocos de frete e pagamento “em breve” e “Finalizar compra” desabilitado, sem persistir pedido nem chamar integrações.

**Architecture:** O carrinho real fica numa chave própria do `localStorage` com apenas referências e é resolvido pelo `CartProvider` via `fetchPublicListing` (um fetch por slug). A página `Checkout` reaproveita toda a lógica de sessão/perfil/endereço/revisão do antigo `PreCheckout`; `ListingDetail` e `CartDialog` passam a operar o carrinho real.

**Tech Stack:** React 19, Vite, React Router, Vitest, Testing Library (`web/`). Sem alterações no backend.

**Spec:** `docs/superpowers/specs/2026-12-19-checkout-page-design.md`

## Global Constraints

- Somente frontend (`web/`): sem alterações em `api/`, migrations, dependências novas ou `.env`.
- Código/comentários em inglês; interface em português.
- Novo carrinho em `amante-da-picanha.cart.listings.v1` guarda só `{kind, slug, variantId?, quantity}`; nunca PII, nome, preço ou texto de opções.
- `amante-da-picanha.cart.v1` e o modo `VITE_USE_MOCKS=true` ficam intactos; itens legados nunca são migrados/reinterpretados e continuam bloqueando o avanço.
- `POST /api/clients/pre-checkout/review/` mantém nome e corpo (`{"address_id": id}`); nenhum item é enviado ao backend e nenhum pedido é criado.
- “Finalizar compra” fica sempre `disabled` sem handler; não exibir sucesso de compra.
- Mensagens de estado usam `role="status"`/`role="alert"`; botões mantêm alvo mínimo de 44 px.
- Não fazer commit nem push durante a execução; aguardar pedido explícito do usuário.

## Review Focus

- Entradas corrompidas/duplicadas no carrinho real (tipo inválido, `variantId` em kit, quantidade inválida, chave > 160) devem ser descartadas sem tocar a chave legada → teste em Task 1 (`cart.test.js`).
- Referência guardada que ficou obsoleta (tipo do anúncio mudou, variante sumiu, preço ausente) deve virar linha indisponível com nome fallback = slug, sem quebrar nem inventar preço → testes em Task 1 e Task 5.
- Quantidade acima de `purchase_limit` (vinda do storage ou de cliques) deve bloquear o “+” no detalhe e no carrinho, e bloquear o checkout → testes em Task 1, 3, 4 e 5.
- Falha transitória em apenas um slug deve deixar o carrinho em erro com retry que só refaz o slug falho, preservando linhas já resolvidas e a chave persistida → testes em Task 1, Task 3 e Task 5.
- Linhas válidas e indisponíveis coexistem: o subtotal soma apenas linhas `ok`, mas o checkout e o “Continuar compra” ficam bloqueados enquanto houver indisponível → testes em Task 3 e Task 5.

## File Map

- `web/src/lib/cart.js`: nova chave/parse/serialize de referências, `listingItemKey`, `cartLineUnavailableMessage`.
- `web/src/lib/CartContext.jsx`: estado do carrinho real, resolução por slug, `listingLines`/`listingStatus`/ações/subtotal.
- `web/src/lib/checkoutIntent.js` (substitui `precheckoutIntent.js`): intenção e destino `/checkout`.
- `web/src/pages/Checkout.jsx` (renomeado de `PreCheckout.jsx`): página, portões de carrinho, revisão com Frete/Pagamento/Finalizar, `CheckoutRedirect`.
- `web/src/pages/ListingDetail.jsx`: botão “Adicionar ao carrinho”.
- `web/src/components/CartDialog.jsx`: linhas reais, controles, estados e bloqueio de avanço.
- `web/src/App.jsx`: rotas `/checkout` e redirect de `/pre-checkout`.
- Páginas de autenticação/`AuthContext`/`GoogleReturn`: usam `checkoutIntent`.
- `web/src/styles.css`: classes `precheckout-*` → `checkout-*` e estilos novos.

---

### Task 1: Carrinho real no armazenamento e no provider

**Files:**
- Modify: `web/src/lib/cart.js`, `web/src/lib/cart.test.js`
- Modify: `web/src/lib/CartContext.jsx`, `web/src/lib/CartContext.test.jsx`

**Interfaces:**
- `cart.js` exporta:
  - `CART_LISTINGS_KEY = 'amante-da-picanha.cart.listings.v1'`
  - `listingItemKey({ kind, slug, variantId }) -> 'single:<slug>:<variantId>' | 'kit:<slug>'`
  - `parseListingCart(raw) -> Array<{ key, kind, slug, variantId: number|null, quantity }>` (não lança; ignora entradas inválidas; última entrada válida de cada chave vence)
  - `serializeListingCart(items) -> string` (single grava `{kind, slug, variantId, quantity}`; kit grava `{kind, slug, quantity}`; sem `key`)
  - `cartLineUnavailableMessage(line) -> string` (usa `reason`, `notice`, `purchaseLimit`; `''` se não houver motivo)
- `CartContext` (`useCart()`) passa a expor, além dos campos atuais:
  - `listingItems`: itens persistidos normalizados
  - `listingLines`: linhas resolvidas `{ key, kind, slug, variantId, quantity, status: 'ok'|'unavailable', reason, notice, name, detail, unitPrice, unitTotalCents, purchaseLimit }`
  - `listingStatus`: `'idle' | 'loading' | 'error' | 'ready'`
  - `addListing({ kind, slug, variantId? })`, `changeListing(key, delta)`, `removeListing(key)`, `retryListingItems()`
  - `units` e `subtotalCents` incluem o carrinho real (`subtotalCents` soma só linhas `ok`).

- [ ] **Step 1: Escrever testes falhos em `web/src/lib/cart.test.js`**

```js
import {
  CART_LISTINGS_KEY,
  cartLineUnavailableMessage,
  listingItemKey,
  parseListingCart,
  serializeListingCart,
} from './cart.js'

it('parses only valid listing references and keeps the last duplicate', () => {
  expect(CART_LISTINGS_KEY).toBe('amante-da-picanha.cart.listings.v1')
  const raw = JSON.stringify([
    { kind: 'single', slug: 'faca', variantId: 3, quantity: 2 },
    { kind: 'single', slug: 'faca', variantId: 3, quantity: 5 },
    { kind: 'kit', slug: 'kit-churrasco', quantity: 1 },
    { kind: 'kit', slug: 'kit-com-variante', variantId: 4, quantity: 1 },
    { kind: 'single', slug: 'faca', variantId: 0, quantity: 1 },
    { kind: 'single', slug: '', variantId: 3, quantity: 1 },
    { kind: 'single', slug: 'x'.repeat(161), variantId: 3, quantity: 1 },
    { kind: 'single', slug: 'faca', variantId: '3', quantity: 1 },
    { kind: 'kit', slug: 'kit-zero', quantity: 0 },
    { kind: 'kit', slug: 'kit-float', quantity: 1.5 },
    { kind: 'caixa', slug: 'faca', quantity: 1 },
    null,
  ])
  expect(parseListingCart(raw)).toEqual([
    { key: 'single:faca:3', kind: 'single', slug: 'faca', variantId: 3, quantity: 5 },
    { key: 'kit:kit-churrasco', kind: 'kit', slug: 'kit-churrasco', variantId: null, quantity: 1 },
  ])
  expect(parseListingCart('{"kind":"kit"}')).toEqual([])
  expect(parseListingCart('not json')).toEqual([])
})

it('serializes listing references without derived keys or kit variant ids', () => {
  const items = parseListingCart(JSON.stringify([
    { kind: 'single', slug: 'faca', variantId: 3, quantity: 2 },
    { kind: 'kit', slug: 'kit', quantity: 1 },
  ]))
  expect(JSON.parse(serializeListingCart(items))).toEqual([
    { kind: 'single', slug: 'faca', variantId: 3, quantity: 2 },
    { kind: 'kit', slug: 'kit', quantity: 1 },
  ])
  expect(listingItemKey({ kind: 'single', slug: 'faca', variantId: 3 })).toBe('single:faca:3')
  expect(listingItemKey({ kind: 'kit', slug: 'kit' })).toBe('kit:kit')
})

it('maps unavailable reasons to fixed Portuguese messages', () => {
  expect(cartLineUnavailableMessage({ reason: 'not_found' })).toBe('Anúncio não encontrado.')
  expect(cartLineUnavailableMessage({ reason: 'notice', notice: 'paused' })).toBe('Anúncio pausado.')
  expect(cartLineUnavailableMessage({ reason: 'notice', notice: 'ended' })).toBe('Anúncio encerrado.')
  expect(cartLineUnavailableMessage({ reason: 'notice', notice: 'unavailable' })).toBe('Anúncio indisponível.')
  expect(cartLineUnavailableMessage({ reason: 'sold_out' })).toBe('Esgotado.')
  expect(cartLineUnavailableMessage({ reason: 'variant_missing' })).toBe('Variante indisponível.')
  expect(cartLineUnavailableMessage({ reason: 'price_unavailable' })).toBe('Preço indisponível.')
  expect(cartLineUnavailableMessage({ reason: 'limit_exceeded', purchaseLimit: 2 }))
    .toBe('Quantidade acima do limite de 2 unidade(s).')
})
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd web && npx vitest run src/lib/cart.test.js`
Expected: FAIL porque os novos exports ainda não existem.

- [ ] **Step 3: Implementar os helpers em `web/src/lib/cart.js`**

Regras do parser: `JSON.parse` dentro de `try/catch`; array apenas; `kind` só `single`/`kit`; `slug` string não vazia com até 160 caracteres; `single` exige `variantId` inteiro seguro > 0; `kit` rejeita `variantId` não nulo; `quantity` inteiro seguro > 0; dedupe por chave mantendo a última entrada válida (ordem do primeiro índice); entradas inválidas somem. Não tocar em `CART_STORAGE_KEY`/`parseStoredCart`.

- [ ] **Step 4: Rodar e ver passar**

Run: `cd web && npx vitest run src/lib/cart.test.js`
Expected: PASS.

- [ ] **Step 5: Escrever testes falhos em `web/src/lib/CartContext.test.jsx`**

Adicionar `vi.mock('../api/listings.js', () => ({ fetchPublicListing: vi.fn() }))`, importar `fetchPublicListing`, `CART_LISTINGS_KEY`, `CART_STORAGE_KEY`, `serializeListingCart`, `parseListingCart`. Usar um probe que renderiza `listingStatus`, `listingItems`, `listingLines` resumidas, `units`, `subtotalCents` e botões para `addListing` (single/kit), `changeListing` (−1), `removeListing` e `retryListingItems`. Fixtures:

```js
const SINGLE = {
  kind: 'single', slug: 'faca', notice: null, sold_out: false,
  product: { name: 'Faca X' },
  variants: [{ id: 3, label: '9 polegadas', available: true, sold_out: false,
    effective_price: '299.90', purchase_limit: 2 }],
}
const KIT = {
  kind: 'kit', slug: 'kit-churrasco', notice: null, title: 'Kit Churrasco',
  sold_out: false, price_from: '199.90',
  items: [{ product: { name: 'Faca' }, quantity: 2 }, { product: { name: 'Tábua' }, quantity: 1 }],
}
```

Cobrir exatamente:

```js
it('adds, increments, changes and removes listing lines without touching the legacy key')
// localStorage v1 = {legacy:2}; addListing single 2x e kit 1x; CART_LISTINGS_KEY
// contém [{kind:'single',slug:'faca',variantId:3,quantity:2},{kind:'kit',slug:'kit-churrasco',quantity:1}];
// v1 continua {legacy:2}; changeListing(-1) reduz; até remover; units soma v1 + reais;
// subtotalCents soma mock (price '100.00' x2) + linhas ok (299.90 + 199.90).

it('fetches each listing slug once and resolves variant and kit lines with subtotal')
// 2 variantes do mesmo slug + 1 kit => fetchPublicListing chamado 2x (slugs 'faca' e 'kit-churrasco');
// linha single: name 'Faca X', detail '9 polegadas', unitPrice '299.90', purchaseLimit 2, status 'ok';
// linha kit: name 'Kit Churrasco', detail '2 itens', unitPrice '199.90', status 'ok';
// subtotalCents e unitTotalCents = priceCents(preço) * quantity.

it('marks definitive single problems unavailable with slug fallback metadata')
// not_found => reason 'not_found', name = slug, detail '', unitPrice/unitTotalCents null;
// variante ausente => 'variant_missing'; kind divergente => 'variant_missing';
// available false/sold_out => 'sold_out'; effective_price null => 'price_unavailable';
// quantity 3 com purchase_limit 2 => 'limit_exceeded' com purchaseLimit 2;
// notice 'paused'/'ended'/'unavailable' => reason 'notice' e notice preservado.

it('marks unavailable kits without inventing prices')
// kit sold_out => 'sold_out'; kit price_from null (sold_out false) => 'price_unavailable';
// kit com notice => 'notice'; not_found de kit => name = slug e preço null.

it('retries only transient slug errors and caches success and not_found')
// linhas: single slug 'ok', single slug 'bad', single slug 'gone';
// ok => detalhe; gone => {kind:'not_found'}; bad => {kind:'unavailable'} na 1a vez e detalhe na 2a;
// listingStatus 'error' enquanto bad falhou; linhas/carrinho preservados;
// retryListingItems(): fetch total = 4; 'ok' e 'gone' chamados 1x, 'bad' 2x; status 'ready'.

it('aborts stale detail reads when the last line is removed')
// deferred para 'faca'; removeListing('single:faca:3') antes de resolver;
// signal.aborted === true; ao resolver, listingStatus fica 'idle' e listingLines [].
```

- [ ] **Step 6: Rodar e ver falhar**

Run: `cd web && npx vitest run src/lib/CartContext.test.jsx`
Expected: FAIL pelos novos campos/ações ausentes.

- [ ] **Step 7: Implementar o carrinho real em `web/src/lib/CartContext.jsx`**

- Ler/persistir a nova chave com `parseListingCart`/`serializeListingCart` (`try/catch` como o carrinho atual). Não alterar a persistência/poda da chave v1.
- Buscar detalhes apenas para slugs distintos de `listingItems` ainda ausentes do cache em memória; `detailsRef` + `retryVersion` para não abortar fetches irmãos a cada resposta. `AbortController` no cleanup; resposta `ok` → `{phase:'ok', listing}`, `not_found` → `{phase:'not_found'}`, `aborted` ignorado, demais → `{phase:'error'}`. `retryListingItems` remove somente entradas `error` do cache e incrementa o gatilho.
- `listingStatus`: `idle` sem itens; `error` se qualquer slug necessário tem `phase:'error'`; `loading` se falta algum detalhe; senão `ready`.
- `listingLines`: uma linha por item resolvido. Metadados base: single `name = listing.product?.name || slug`, `detail = variant?.label || ''`, `unitPrice = variant?.effective_price ?? null`, `purchaseLimit = variant?.purchase_limit ?? null`; kit `name = listing.title || slug`, `detail = items.length ? \`${items.length} ${items.length === 1 ? 'item' : 'itens'}\` : ''`, `unitPrice = listing.price_from ?? null`, `purchaseLimit = null`. `unitTotalCents = unitPrice === null ? null : priceCents(unitPrice) * quantity`.
- Precedência de motivo: `not_found` antes de qualquer metadado; depois `notice` (se `listing.notice !== null`); depois `sold_out` (`listing.sold_out` ou, no single, `!variant.available || variant.sold_out`); depois `variant_missing` (tipo divergente ou variante inexistente); depois `price_unavailable`; depois `limit_exceeded` (`purchaseLimit !== null && quantity > purchaseLimit`); senão `ok`.
- `addListing` valida o formato, incrementa 1 na linha existente ou cria com `quantity: 1`; `changeListing(key, delta)` soma delta e remove quando `<= 0` (ignora delta não inteiro/overflow); `removeListing` filtra por `key`.
- `listingsStatus`/lines/items/actions entram no `value`; `subtotalCents = subtotal mock atual + soma de unitTotalCents das linhas status 'ok'`; `units = soma v1 + soma das quantidades de listingItems`.

- [ ] **Step 8: Rodar e ver passar**

Run: `cd web && npx vitest run src/lib/cart.test.js src/lib/CartContext.test.jsx`
Expected: PASS (incluindo os testes antigos de poda).

---

### Task 2: Renomear pré-checkout para checkout e intenção

**Files:**
- Create: `web/src/lib/checkoutIntent.js`, `web/src/lib/checkoutIntent.test.js` (removendo `precheckoutIntent*.js`)
- Rename: `web/src/pages/PreCheckout.jsx` → `web/src/pages/Checkout.jsx`; `web/src/pages/PreCheckout.test.jsx` → `web/src/pages/Checkout.test.jsx`
- Modify: `web/src/App.jsx`, `web/src/auth/AuthContext.jsx`, `web/src/components/CartDialog.jsx`, `web/src/pages/AccountLogin.jsx`, `AccountSignup.jsx`, `VerifyEmail.jsx`, `VerifyEmailKey.jsx`, `PasswordReset.jsx`, `PasswordResetKey.jsx`, `GoogleReturn.jsx`, `web/src/styles.css`
- Tests: `web/src/auth/AuthContext.test.jsx`, `web/src/components/CartDialog.test.jsx`, `web/src/components/ClientPageLayout.test.jsx`, `web/src/pages/AccountLogin.test.jsx`, `AccountSignup.test.jsx`, `VerifyEmail.test.jsx`, `VerifyEmailKey.test.jsx`, `PasswordReset.test.jsx`, `PasswordResetKey.test.jsx`, `GoogleReturn.test.jsx`

**Interfaces:**
- `checkoutIntent.js`: `CHECKOUT_PATH = '/checkout'`, `CHECKOUT_INTENT_KEY = 'amante-da-picanha.checkout-intent.v1'`, valor fixo `'checkout'`, `markCheckoutIntent()`, `hasCheckoutIntent(location)`, `checkoutDestination(location)`, `checkoutState(location)` (`{ checkout: true }`), `clearCheckoutIntent()`.
- `Checkout.jsx`: `export default function Checkout({ catalogStatus, onRetryCatalog })` e `export function CheckoutRedirect()` que faz `<Navigate to="/checkout" replace state={location.state} />`.
- `App.jsx`: rota `/checkout` → `<Checkout ... />`; rota `/pre-checkout` → `<CheckoutRedirect />`.

- [ ] **Step 1: Escrever/atualizar testes (primeiro, para renomeação)**

Substituir `precheckoutIntent.test.js` por `checkoutIntent.test.js` cobrindo: chave/valor fixos, `checkoutDestination({}) === '/checkout'`, `checkoutState({})` igual a `{ checkout: true }`, fallback em memória com `Storage` lançando, aceita só `state.checkout === true` (rejeita `precheckout: true`, string, número, query/next hostil) e retorno `/account` sem intenção.

Em `Checkout.test.jsx` (renomeado): importar `Checkout` e `CheckoutRedirect`, trocar rotas/`initialEntries` de `/pre-checkout` para `/checkout`, título `'Checkout'`, lista `'Etapas do checkout'`, `clearCheckoutIntent`, ids `checkout-*`. Adicionar:

```js
function RedirectProbe() {
  const location = useLocation()
  return <p data-testid="redirect-target">{location.pathname}|{String(location.state?.checkout === true)}</p>
}

it('redirects the legacy /pre-checkout route to /checkout preserving state', async () => {
  render(
    <MemoryRouter initialEntries={[{ pathname: '/pre-checkout', state: { checkout: true } }]}>
      <Routes>
        <Route path="/pre-checkout" element={<CheckoutRedirect />} />
        <Route path="/checkout" element={<RedirectProbe />} />
      </Routes>
    </MemoryRouter>,
  )
  expect(await screen.findByTestId('redirect-target')).toHaveTextContent('/checkout|true')
})
```
Atualizar todos os testes de autenticação/Google/AuthContext/CartDialog/ClientPageLayout: `PRECHECKOUT_INTENT_KEY`→`CHECKOUT_INTENT_KEY`, `'precheckout'`→`'checkout'`, rotas/labels `/pre-checkout`→`/checkout`, estado `{ precheckout: true }`→`{ checkout: true }`; CartDialog agora navega para `/checkout` e marca `markCheckoutIntent`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd web && npx vitest run src/lib/checkoutIntent.test.js src/pages/Checkout.test.jsx src/components/CartDialog.test.jsx src/auth/AuthContext.test.jsx src/pages/AccountLogin.test.jsx`
Expected: FAIL por módulos/rotas/constantes renomeados ainda ausentes.

- [ ] **Step 3: Implementar a renomeação**

- Criar `checkoutIntent.js` conforme interface (mesma lógica do antigo arquivo, novos nomes/chave/valor/estado/destino); remover `precheckoutIntent.js` e imports antigos em `AuthContext`, páginas de autenticação, `GoogleReturn`, `Checkout` e `CartDialog`.
- Renomear `PreCheckout.jsx` para `Checkout.jsx`: componente `Checkout`, import `checkoutState`, classes e ids `precheckout-*` → `checkout-*`, `<ol aria-label="Etapas do checkout">`, `title="Checkout"`, `intro="Confira os dados e os itens antes de finalizar. Frete e pagamento estarão disponíveis em breve."`.
- Exportar `CheckoutRedirect` com `useLocation` + `Navigate` (`useLocation` já é importado; adicionar `Navigate`).
- `App.jsx`: importar `Checkout, { CheckoutRedirect }`; trocar a rota `/pre-checkout` por `/checkout` e adicionar `/pre-checkout` → `<CheckoutRedirect />`.
- `CartDialog.jsx`: `markCheckoutIntent` e `navigate('/checkout')`.
- Páginas de autenticação/`GoogleReturn`: links/`navigate` para `/checkout`, helpers renomeados. `VerifyEmailKey` e `PasswordResetKey` mantêm `state={checkoutState(location)}`.
- `styles.css`: renomear as 4 regras `precheckout-*` para `checkout-*`.
- `grep -rn "precheckout\|pre-checkout\|PreCheckout\|Pré-checkout" web/src` deve sobrar somente com a rota legada em `App.jsx` e o teste do redirect.

- [ ] **Step 4: Rodar e ver passar**

Run: `cd web && npx vitest run src/lib/checkoutIntent.test.js src/pages/Checkout.test.jsx src/components/CartDialog.test.jsx src/auth/AuthContext.test.jsx src/pages/AccountLogin.test.jsx src/pages/AccountSignup.test.jsx src/pages/VerifyEmail.test.jsx src/pages/VerifyEmailKey.test.jsx src/pages/PasswordReset.test.jsx src/pages/PasswordResetKey.test.jsx src/pages/GoogleReturn.test.jsx`
Expected: PASS.

---

### Task 3: Checkout com itens reais, frete/pagamento e finalizar

**Files:**
- Modify: `web/src/pages/Checkout.jsx`, `web/src/pages/Checkout.test.jsx`, `web/src/styles.css`

**Consumes:** campos de `useCart()` da Task 1 (`listingItems`, `listingLines`, `listingStatus`, `retryListingItems`); `cartLineUnavailableMessage` de `../lib/cart.js`.
**Produces:** `ReviewedData({ profile, address, items, listingLines, subtotalCents, ... })` com resumo real, blocos Frete/Pagamento e “Finalizar compra” desabilitado.

- [ ] **Step 1: Escrever testes falhos em `web/src/pages/Checkout.test.jsx`**

Atualizar `makeCart(quantities = { [PRODUCT.slug]: 2 }, overrides = {})` para incluir `listingItems: []`, `listingLines: []`, `listingStatus: 'idle'`, `retryListingItems: vi.fn()`, aplicando `...overrides` no retorno. Adicionar fixture:

```js
function kitLine(overrides = {}) {
  return {
    key: 'kit:kit-churrasco', kind: 'kit', slug: 'kit-churrasco', variantId: null,
    quantity: 1, status: 'ok', reason: null, notice: null,
    name: 'Kit Churrasco', detail: '2 itens', unitPrice: '199.90',
    unitTotalCents: 19990, purchaseLimit: null, ...overrides,
  }
}
```

No teste existente de “Dados revisados”, trocar `expect(queryByRole('button', { name: /Pagar|Finalizar compra/i })).not.toBeInTheDocument()` por `expect(screen.getByRole('button', { name: 'Finalizar compra' })).toBeDisabled()`. Adicionar:

```js
it('shows real cart items, freight and payment placeholders and a disabled finalize', async () => {
  // cart com listingItems/listingLines status ok (single 'Faca Heineken — 9 polegadas'
  // unitPrice '299.90' qty 1, subtotalCents 29990, listingStatus 'ready');
  // fluxo: HOME -> selecionar -> Revisar dados
  // expect heading 'Frete' + 'Em breve: o cálculo do frete será feito pelo Melhor Envio.'
  // expect heading 'Pagamento' + 'Em breve: o pagamento será processado pelo Mercado Pago.'
  // expect text /Faca Heineken — 9 polegadas/ e /1 × R\$\s*299,90/ e 'Subtotal ilustrativo'
  // botão 'Finalizar compra' disabled, aria-describedby='checkout-finalize-note';
  // #checkout-finalize-note com 'Frete e pagamento ainda não estão disponíveis. Nenhum pedido foi criado nem cobrado.'
  // guardar contagem de chamadas de reviewCheckout/updateClientProfile/createAddress/updateAddress/
  // fetchAddresses/fetchClientProfile/fetchReadiness; user.click(finalize); contagens iguais.
})

it('shows listing cart loading without empty-cart or login prompts')
// makeCart({}, { listingItems: [...], listingStatus: 'loading', listingLines: [] });
// body tem role=status 'Carregando itens do carrinho…'; sem 'Seu carrinho está vazio.' e sem 'Revisar dados'.

it('shows listing cart resolution error and retries only the resolution')
// makeCart({}, { listingItems: [...], listingStatus: 'error' }); alert
// 'Não foi possível carregar os itens do carrinho.'; texto 'Seus itens continuam no carrinho. Tente carregar os detalhes novamente.';
// botão 'Tentar de novo' chama cart.retryListingItems 1x (não onRetryCatalog).

it('blocks checkout with unavailable items by name and reason without prices')
// makeCart({}, { listingItems: [3 refs], listingStatus: 'ready', listingLines: [...], subtotalCents: 0 });
// linhas: {name:'Faca X', reason:'sold_out', ...}, {name:'slug-antigo', reason:'not_found', ...},
// {name:'Faca Limite', reason:'limit_exceeded', purchaseLimit: 2, ...};
// heading 'Itens indisponíveis no carrinho'; textos /Faca X — Esgotado\./,
// /slug-antigo — Anúncio não encontrado\./, /Faca Limite — Quantidade acima do limite de 2 unidade\(s\)\./;
// sem 'R$'; sem 'Revisar dados'; botão 'Abrir carrinho' (com dialog #cart, spy em showModal) e link 'Voltar ao catálogo'.

it('invalidates a ready review when a real cart line quantity changes')
// review pronto com listingItems/listingLines ok; trocar cart para quantity 2/subtotal dobrado
// e rerenderPage(); some 'Dados revisados'; aparece /itens do carrinho mudaram/i.
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd web && npx vitest run src/pages/Checkout.test.jsx`
Expected: FAIL (novos textos/portões ausentes).

- [ ] **Step 3: Implementar `Checkout.jsx`**

- `const { listingItems = [], listingLines = [], listingStatus = 'idle', retryListingItems } = cart`; `unavailableLines = listingLines.filter(l => l.status === 'unavailable')`.
- `cartReady = (listingItems.length === 0 || (listingStatus === 'ready' && unavailableLines.length === 0))`; `hasValidCart = entries.length > 0 || (listingItems.length > 0 && listingStatus === 'ready' && listingLines.every(l => l.status === 'ok'))`.
- Ordem dos portões do body, todos com `view = 'ready'` exceto o último formulário: (1) catálogo loading; (2) catálogo error; (3) `cart.blocked` legado (inalterado); (4) `listingItems.length > 0 && listingStatus === 'loading'` → `<p className="account-pending" role="status">Carregando itens do carrinho…</p>`; (5) `listingStatus === 'error'` → `<AuthAlert tone="error" autoFocus>Não foi possível carregar os itens do carrinho.</AuthAlert>`, `<p className="account-pending">Seus itens continuam no carrinho. Tente carregar os detalhes novamente.</p>` e botão `Tentar de novo` chamando `retryListingItems`; (6) vazio quando `entries.length === 0 && listingItems.length === 0`; (7) `unavailableLines.length > 0` → seção “Itens indisponíveis no carrinho”, `AuthAlert` “Alguns itens não podem ser comprados agora. Ajuste o carrinho para continuar.”, `<ul className="checkout-unavailable-list">` com `<li key={line.key}><strong>{line.name}</strong> — {cartLineUnavailableMessage(line)}</li>`, botão `Abrir carrinho` (`backToCart`) e `<Link to="/">Voltar ao catálogo</Link>`; (8) `client.view === 'ready'` (fluxo atual).
- `requestReview` ganha guarda `|| !cartReady` (junto das condições atuais, antes de gerar epoch); botão `Revisar dados` ganha `disabled` com `|| !cartReady`.
- `cartKey` = combinação ordenada de `${slug}:${count}` para `cart.purchasable` e `${key}:${quantity}` para `cart.listingItems ?? []`, separada por `|`.
- Passo atual das etapas: só avança de `Carrinho` para `Identificação` quando `catalogStatus === 'success' && hasValidCart && !cart.blocked`.
- `ReviewedData` recebe `listingLines` e renderiza na mesma `<ul>` de itens os itens mock atuais e, para cada linha real `ok`, `<li key={line.key}><span>{line.name}{line.detail ? \` — ${line.detail}\` : ''}</span><span>{line.quantity} × {formatBRL(line.unitPrice)}</span></li>`; prefiral chaves mock como `` `mock:${product.slug}` `` para não colidir.
- Após o bloco de itens/subtotal, adicionar:
  - `<h3>Frete</h3><p>Em breve: o cálculo do frete será feito pelo Melhor Envio.</p>` em `.checkout-placeholder`;
  - `<h3>Pagamento</h3><p>Em breve: o pagamento será processado pelo Mercado Pago.</p>` em `.checkout-placeholder`;
  - `.checkout-finalize` com `<button className="account-submit" type="button" disabled aria-describedby="checkout-finalize-note">Finalizar compra</button>` e `<p id="checkout-finalize-note" className="account-pending">Frete e pagamento ainda não estão disponíveis. Nenhum pedido foi criado nem cobrado.</p>`.
- Manter os botões existentes `Editar dados`, `Editar endereço`, `Voltar ao carrinho`.
- Adicionar CSS em `styles.css`: `.checkout-placeholder`, `.checkout-finalize`, `.checkout-unavailable-list` (cartões com `border:1px solid var(--line)`, `border-radius:.5rem`, `background:var(--surface)`, espaçamento consistente; lista sem marcadores com quebra de linha).

- [ ] **Step 4: Rodar e ver passar**

Run: `cd web && npx vitest run src/pages/Checkout.test.jsx`
Expected: PASS.

---

### Task 4: Adicionar ao carrinho no detalhe do anúncio

**Files:**
- Modify: `web/src/pages/ListingDetail.jsx`, `web/src/pages/ListingDetail.test.jsx`, `web/src/pages/StorefrontKit.test.jsx`, `web/src/styles.css`

**Consumes:** `useCart()` (`addListing`, `listingItems`) e `listingItemKey` da Task 1.
**Produces:** botão “Adicionar ao carrinho” sempre presente e habilitado só quando comprável; status “Adicionado ao carrinho.” com “Abrir carrinho”; helper de limite com `aria-describedby`.

- [ ] **Step 1: Atualizar/adicional testes em `ListingDetail.test.jsx`**

- Envolver `renderPage` e os renders diretos (linhas ~251 e ~714) com `<CartProvider products={[]} productsLoaded={false}>`; limpar `localStorage` no `beforeEach`; importar `CartProvider`, `CART_LISTINGS_KEY`.
- Atualizar as expectativas antigas que proibiam compra: em todos os testes que checam `Compra online...` ou botão `/comprar|carrinho/`, passar a exigir `getByRole('button', { name: 'Adicionar ao carrinho' })`: habilitado para single/kit disponíveis, desabilitado para esgotado/pausado/encerrado/indisponível/histórico e sem os textos antigos “Compra online ainda não disponível...” / “Compra online suspensa para este kit.” (o de pausa continua com o aviso `Este anúncio está pausado...`).
- Adicionar:

```js
it('adds the selected variant, shows status and respects the purchase limit')
// single padrão: clicar 'Adicionar ao carrinho' uma vez grava em CART_LISTINGS_KEY
// [{kind:'single',slug:'faca-heineken',variantId:3,quantity:1}];
// status 'Adicionado ao carrinho.' + botão 'Abrir carrinho';
// segundo clique => quantity 2; botão disabled, nome acessível ainda 'Adicionar ao carrinho',
// aria-describedby='listing-cart-limit' e texto 'Limite de 2 unidade(s) no carrinho atingido.';
// clicar no botão desabilitado não altera o storage.

it('switches variants without carrying the added status')
// variante 3 disponível e variante 4 (no fixture, esgotada): após adicionar a 3,
// clicar na 4 limpa 'Adicionado ao carrinho.' e desabilita o botão.

it('adds a kit and disables excluded or sold out kits')
// kit padrão: botão enabled; clique => CART_LISTINGS_KEY [{kind:'kit',slug:'kit-churrasco',quantity:1}];
// kit sold_out => botão disabled sem status; kit paused => botão disabled sem status.

it('starts disabled when the stored quantity already reached the limit')
// seed CART_LISTINGS_KEY com quantity 2 na variante 3 antes do render;
// botão disabled com aria-describedby e texto do limite.
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd web && npx vitest run src/pages/ListingDetail.test.jsx`
Expected: FAIL (botão/status ausentes).

- [ ] **Step 3: Implementar em `ListingDetail.jsx` e `styles.css`**

- `const { addListing, listingItems = [] } = useCart()`; estado `addedKey` (string|null) em vez de booleano (troca de variante/slug limpa o status sem efeito).
- Chave/ref: kit `ref = { kind:'kit', slug: listing.slug }`, single `ref = { kind:'single', slug: listing.slug, variantId: variant.id }`; `key = listingItemKey(ref)`.
- `selectedQuantity = listingItems.find(i => i.key === key)?.quantity ?? 0` para single; `limitReached = variant?.purchase_limit !== null && variant?.purchase_limit !== undefined && selectedQuantity >= variant.purchase_limit`.
- `canAddKit = !blocked && !listing.sold_out && listing.price_from !== null && listing.price_from !== undefined`; `canAddSingle = !blocked && !listing.sold_out && Boolean(variant) && variant.available && !variant.sold_out && variant.effective_price !== null && variant.effective_price !== undefined && !limitReached`; `canAdd = isKit ? canAddKit : canAddSingle`.
- `handleAddToCart`: guarda `if (!canAdd) return`; `addListing(ref); setAddedKey(key)`.
- Bloco de ação (sempre renderizado):
  - `<div className="listing-cart-action">` com botão `Adicionar ao carrinho` (`type="button" className="account-submit" disabled={!canAdd} aria-describedby={limitReached ? 'listing-cart-limit' : undefined} onClick={handleAddToCart}`);
  - se `limitReached`: `<p id="listing-cart-limit" className="field-hint">Limite de {variant.purchase_limit} unidade(s) no carrinho atingido.</p>`;
  - se `addedKey === key`: `<p className="listing-cart-status" role="status">Adicionado ao carrinho. <button type="button" className="account-inline" onClick={() => document.getElementById('cart')?.showModal()}>Abrir carrinho</button></p>`.
- Posicionamento: single — logo após o bloco `listing-price` (fora do condicional `variant`), antes do hint de limite comercial/opções; kit — dentro do fragmento do kit logo após `listing-price`, antes de `Componentes do kit`.
- Remover os parágrafos `listing-note` “Compra online ainda não disponível para este anúncio/kit.” e “Compra online suspensa para este kit.”; manter o link `Voltar ao catálogo` no single e no kit.
- `styles.css`: `.listing-cart-action{display:grid;gap:.5rem;justify-items:start;margin-top:.8rem}`, `.listing-cart-status{margin:0;color:var(--fg);line-height:1.5}`, `.listing-cart-action .account-submit:disabled{cursor:not-allowed}`.

- [ ] **Step 4: Atualizar `StorefrontKit.test.jsx` (parte 1)**

No teste do kit real, trocar as expectativas de ausência de compra por: botão `Adicionar ao carrinho` visível/habilitado; textos “Compra online...” ausentes; após clique, status “Adicionado ao carrinho.” e `#cart-count` com `1`.

- [ ] **Step 5: Rodar e ver passar**

Run: `cd web && npx vitest run src/pages/ListingDetail.test.jsx src/pages/StorefrontKit.test.jsx`
Expected: PASS.

---

### Task 5: Diálogo do carrinho com linhas reais e fluxo até o checkout

**Files:**
- Modify: `web/src/components/CartDialog.jsx`, `web/src/components/CartDialog.test.jsx`, `web/src/pages/StorefrontKit.test.jsx`, `web/src/styles.css`

**Consumes:** `useCart()` real (`listingItems`, `listingLines`, `listingStatus`, `retryListingItems`, `changeListing`, `removeListing`), `cartLineUnavailableMessage`, `markCheckoutIntent`.

- [ ] **Step 1: Escrever testes falhos em `CartDialog.test.jsx`**

Adicionar `vi.mock('../api/listings.js', () => ({ fetchPublicListing: vi.fn() }))` e mockar `fetchPublicListing` por slug com fixtures (`SINGLE_DETAIL` e `KIT_DETAIL` equivalentes aos da Task 1). Estender `renderCart({..., listingItems = null})` para semear `CART_LISTINGS_KEY` com `JSON.stringify(listingItems)` quando informado; `beforeEach` limpa localStorage e `vi.resetAllMocks()`. Adicionar:

```js
it('renders real single and kit lines with prices, totals and navigates to /checkout')
// quantities {}; listingItems [single qty 2 variant 3, kit qty 1];
// find 'Faca Heineken' com /9 polegadas · R\$\s*299,90 por unidade/, quantidade 2, total R$ 599,80;
// 'Kit Churrasco' com /2 itens · R\$\s*199,90 por unidade/, total R$ 199,90;
// #cart-total R$ 799,70; clique 'Continuar compra' => 'Checkout aberto' e
// sessionStorage CHECKOUT_INTENT_KEY === 'checkout'.

it('shows loading while listing details resolve, then the line')
// fetchPublicListing retorna promise pendente; exibe 'Carregando detalhes do carrinho…'
// e nenhum botão Continuar; ao resolver, mostra a linha e habilita Continuar.

it('shows a transient error and retries only the failed read')
// fetchPublicListing resolve {kind:'unavailable'} e depois {kind:'ok', listing: SINGLE_DETAIL};
// alerta/mensagem de erro do carrinho + 'Tentar de novo'; clique chama fetch de novo (2x no total)
// e exibe a linha; carrinho persistido permanece.

it('renders unavailable lines with name fallback, reason and without subtotal contribution')
// linha not_found slug 'sumiu' + linha single ok; mostra 'sumiu' (sem preço) e
// 'Anúncio não encontrado.'; + desabilitado na linha indisponível;
// #cart-total soma só a linha ok; 'Continuar compra' disabled.

it('blocks the breakpoint and explains when quantity exceeds the purchase limit')
// linha qty 3 com purchase_limit 2 => alerta 'Quantidade acima do limite de 2 unidade(s).';
// 'Continuar compra' disabled; clique '−' até 2 => alerta some, status ok, Continuar enabled.

it('disables + at the purchase limit and updates quantities/removal in storage')
// linha qty 2 limite 2 => '+' disabled e '−' enabled; clicar '−' => qty 1, '+' habilitado;
// 'Remover' => linha some, storage da chave real vira []; 'Seu carrinho está vazio.' visível.

it('keeps legacy items blocked beside valid listing lines')
// v1 com {legacy:2} e linha real ok; seção de legados continua, 'Continuar compra' disabled,
// legado preservado no storage; remover legado destrava somente se a linha real seguir ok.
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `cd web && npx vitest run src/components/CartDialog.test.jsx`
Expected: FAIL.

- [ ] **Step 3: Implementar `CartDialog.jsx` e CSS**

- Desestruturar do `useCart()` os novos campos. `listingLoading = listingItems.length > 0 && listingStatus === 'loading'`; `listingFailed = listingItems.length > 0 && listingStatus === 'error'`; `loading = status === 'loading' || listingLoading`; `failed = status === 'error' || listingFailed`; `handleRetry` chama `onRetry()` se `status === 'error'` e `retryListingItems()` se houver `listingItems`.
- Renderizar loading com `loading`, erro com `failed` (mesma mensagem “Não foi possível carregar os detalhes do carrinho.” + botão “Tentar de novo” com `onClick={handleRetry}`), sucesso quando `!loading && !failed`.
- `#cart-empty` fica oculto também quando `listingItems.length > 0`.
- Na mesma `<ul id="cart-items">`, após as linhas mock, renderizar cada `line` de `listingLines`:
  - `<li key={line.key} data-cart-key={line.key}>`; `<strong className="cart-name">{line.name}</strong>`;
  - `<small className="cart-detail">` com `[line.detail, line.unitPrice ? \`${formatBRL(line.unitPrice)} por unidade\` : null].filter(Boolean).join(' · ')` quando houver algo;
  - se `line.status === 'unavailable'`: `<p className="cart-line-alert" role="alert">{cartLineUnavailableMessage(line)}</p>`;
  - controles `.cart-controls` com botões `−` (`data-change="-1"`), quantidade, `+` (`data-change="1"`, `disabled={line.status !== 'ok' || (line.purchaseLimit !== null && line.quantity >= line.purchaseLimit)}`) e `Remover` (`data-change="remove"`), `aria-label` no padrão `Diminuir quantidade — ${line.name}${line.detail ? `, ${line.detail}` : ''}` / `Aumentar quantidade — ...` / `Remover — ...`;
  - se `line.unitTotalCents !== null`: `<small className="cart-line-total">{formatCents(line.unitTotalCents)}</small>`.
- `handleRowClick`: se `row.dataset.cartKey`, chamar `removeListing(key)` ou `changeListing(key, Number(action))`; senão manter o caminho mock (`remove`/`change(slug, ...)`). Manter `pendingFocus`.
- `allListingOk = listingItems.length === 0 || (listingStatus === 'ready' && listingLines.length === listingItems.length && listingLines.every(l => l.status === 'ok'))`; `canContinue = !blocked && allListingOk && (entries.length > 0 || listingItems.length > 0)`; `handleContinue` usa `canContinue`, `markCheckoutIntent()`, fecha o dialog e navega para `/checkout`.
- Ações visíveis quando `entries.length > 0 || legacy.length > 0 || listingItems.length > 0`.
- `styles.css`: `.cart-line-alert{margin:.35rem 0;color:#f0b3b3;font-size:.82rem;line-height:1.4}`, `.cart-line-total{display:block;margin-top:.35rem;color:var(--fg);font-weight:600}`, `#cart button:disabled{opacity:.55;cursor:not-allowed}`.

- [ ] **Step 4: Rodar e ver passar**

Run: `cd web && npx vitest run src/components/CartDialog.test.jsx`
Expected: PASS (incluindo todos os testes antigos de legado e modo mock).

- [ ] **Step 5: Completar `StorefrontKit.test.jsx` (fluxo até o checkout)**

Depois de adicionar o kit e conferir `#cart-count` = 1, abrir o carrinho (`Abrir carrinho`), conferir dentro de `#cart` “Kit Churrasco” e `/2 itens · R\$\s*199,90 por unidade/`, clicar “Continuar compra” e ver o heading `Checkout` da página (estado anônimo mostra a orientação de entrar). Ajustar apenas os mocks de auth/catálogo se necessário, sem mocks de `api/listings.js`.

- [ ] **Step 6: Verificação final**

Run:
```bash
cd web && npm test && npm run lint && npm run build
git diff --check
```
Expected: suíte inteira verde, lint sem erros novos, build ok, sem diff em `api/`. Aguardar pedido explícito para commit/push em `develop`.
