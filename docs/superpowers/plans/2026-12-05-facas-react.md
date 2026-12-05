# Facas Page in React Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move the single-file knives page into a Vite + React app under `web/`, with the catalog fed by a mockable data layer shaped for a future Django REST Framework API.

**Architecture:** React renders the page shell, catalog, carousel and cart. The existing imperative Three.js scroll scene is preserved in `src/scene/knife-scene.js` and mounted by one `KnifeScene` component. `listProducts()` returns DRF-shaped mocks today and fetches the API tomorrow; cart prices come from the same product data.

**Tech Stack:** Node 24, npm 11, Vite, React, Vitest, Three.js r128 (global via CDN), CSS copied from the current HTML.

**Spec:** `docs/superpowers/specs/2026-12-05-facas-react-design.md`

## Global Constraints

- App lives in `web/`; `FERRO — Chef’s Knife No. 7.html` and the root `assets/` stay untouched except for two extracted image files (`assets/logo.png`, `assets/finish.webp`).
- JavaScript + JSDoc only. Do not add TypeScript.
- Dependencies: the Vite React template plus Vitest. No router, state library, React Query, MSW, React Three Fiber or GLB work.
- Three.js stays r128, loaded as a global script from the existing CDN URL. Do not upgrade or rewrite the camera path.
- The product contract is `{ id, slug, name, detail, price, image, category }`; `price` is a decimal string; API responses are DRF paginated or a plain array.
- Legacy slugs are preserved byte-for-byte, including `%C3%A1`, `%C3%A9` and `t-abua-picanheira-roxa`.
- Cart storage key stays `amante-da-picanha.cart.v1`; stored cart data is never cleared on a failed product request.
- `VITE_USE_MOCKS` defaults to true; `VITE_API_URL` defaults to `/api/produtos/`; the dev proxy targets `http://localhost:8000`.
- `file://` support is dropped. The app runs through Vite or a static server.
- Preserve every existing CSS selector, ID and class that the current page uses.
- There is no git repository. Each task ends with its verification commands instead of a commit; if a repository is created later, commit after every task.

## Review Focus

- Legacy cart keys with percent-encoding and the `t-abua-picanheira-roxa` typo must survive read, add, remove and reload. Tested in Task 2 (fixtures) and Task 3 (storage parsing and seeded browser check).
- React StrictMode mounts the scene effect twice in development. The second mount must not stack listeners, duplicate canvases or leave a lost WebGL context. Checked in Task 5.
- The catalog loads after the scene mounts; its height changes. Scrolling to the bottom before the mock resolves must not leave a stale clip path. Checked in Task 5 with a slow mock and a `ResizeObserver`.
- A failed product request with a saved cart must keep the quantities and offer retry, not wipe storage. Checked in Task 3.
- A pointer drag that ends outside the card or over a button must not add a product or leave the carousel dragged. Checked in Task 4.

---

### Task 1: Vite app, assets and static shell

**Files:**
- Create: `web/package.json`, `web/vite.config.js`, `web/index.html`, `web/src/main.jsx`, `web/src/App.jsx`, `web/src/styles.css`
- Create: `web/src/components/SvgDefs.jsx`, `Backdrop.jsx`, `Nav.jsx`, `Socials.jsx`, `Chapters.jsx`, `KnifeScene.jsx`, `Catalog.jsx`
- Create (extracted): `assets/logo.png`, `assets/finish.webp`
- Reference: `FERRO — Chef’s Knife No. 7.html` lines 9–142 (CSS), 144–237 (shell markup), 458–693 (scene, ported in Task 5)

**Interfaces:**
- Produces a page with the stable hooks later tasks need: `#gl`, `#story`, `#catalog`, `#cut-glint`, `#z`, `.chap`, `.scroll-cue`, `.logo img`.
- Produces `Nav` with a temporary `units = 0` and a cart button that calls `document.getElementById('cart')?.showModal()`.
- Produces `KnifeScene` as a canvas-only component and `Catalog` as an empty `<section id="catalog" aria-label="Catálogo de produtos" />` placeholder. Tasks 4 and 5 fill them.

- [ ] **Step 1: Scaffold the app and install dependencies**

Run from the repository root:

```bash
npm create vite@latest web -- --template react
cd web
npm install
npm install -D vitest
```

Expected: `web/package.json` contains `react`, `react-dom`, `vite`, `@vitejs/plugin-react` and `vitest`.

- [ ] **Step 2: Remove the Vite demo files**

Delete `web/src/App.css`, `web/src/index.css`, `web/src/assets/react.svg` and `web/public/vite.svg`. Keep `web/.gitignore`.

- [ ] **Step 3: Write `web/vite.config.js`**

```js
import { defineConfig, searchForWorkspaceRoot } from 'vite'
import react from '@vitejs/plugin-react'
import { fileURLToPath } from 'node:url'

const repoRoot = fileURLToPath(new URL('..', import.meta.url))

export default defineConfig({
  plugins: [react()],
  server: {
    fs: { allow: [repoRoot, searchForWorkspaceRoot(process.cwd())] },
    proxy: { '/api': 'http://localhost:8000' },
  },
})
```

- [ ] **Step 4: Write `web/index.html`**

Use `lang="pt-BR"`, the original viewport meta, title `Facas | Amante da Picanha`, the two Google Fonts links from the current `<head>`, `<div id="root"></div>`, the Three.js r128 script URL from line 367, and `<script type="module" src="/src/main.jsx"></script>`. Do not include the GLTFLoader or `knife-no7.glb.js` scripts.

- [ ] **Step 5: Extract the two base64 images**

Run from the repository root:

```bash
python3 - <<'PY'
import base64, re
from pathlib import Path
html = Path('FERRO — Chef’s Knife No. 7.html').read_text()
logo = re.search(r'<a class="logo"[^>]*><img src="data:image/png;base64,([^"]+)"', html, re.S).group(1)
finish = re.search(r'<img hidden id="finish"[^>]*src="data:image/webp;base64,([^"]+)"', html, re.S).group(1)
Path('assets/logo.png').write_bytes(base64.b64decode(logo))
Path('assets/finish.webp').write_bytes(base64.b64decode(finish))
PY
file assets/logo.png assets/finish.webp
```

Expected: PNG, 744 × 272, and a WebP image. Both files are non-zero.

- [ ] **Step 6: Write `web/src/styles.css`**

Copy the CSS inside the current `<style>` block (lines 10–141) verbatim. Change only the barbecue background URL to `url("../../assets/picanha-na-brasa.webp")`. Do not rename IDs or classes.

- [ ] **Step 7: Port the shell components**

From the current HTML:
- `SvgDefs.jsx`: lines 145–159. Convert SVG presentation attributes to JSX camelCase (`colorInterpolationFilters`, `stopColor`, `stopOpacity`, `strokeWidth`, `strokeLinecap`, `floodColor`) and the inline style to an object.
- `Backdrop.jsx`: lines 160–187, same conversions.
- `Socials.jsx`: lines 195–199, importing the three icons from `../../../assets/instagram.png`, `facebook.png` and `whatsapp.png` and using them as `src` values.
- `Chapters.jsx`: lines 201–226, including `#cut-glint`, `#z` and the `.scroll-cue` button with its initial `hidden` attribute. Keep `data-c` exactly.
- `Nav.jsx`: lines 189–194, with `import logo from '../../../assets/logo.png'`, `src={logo}`, `width="744" height="272"`, `aria-label={\`Abrir carrinho, 0 itens\`}`, a temporary constant `units = 0`, and the click handler from the Interfaces block. Task 3 replaces the constant with `useCart().units`.

- [ ] **Step 8: Compose the app**

`web/src/main.jsx`:

```jsx
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.jsx'
import './styles.css'

createRoot(document.getElementById('root')).render(
  <StrictMode><App /></StrictMode>,
)
```

`web/src/App.jsx` renders, in this order: `SvgDefs`, `Backdrop`, `KnifeScene`, `Nav`, `Socials`, `Chapters`, `<main id="story" />`, `Catalog`. `KnifeScene.jsx` is `<canvas id="gl" aria-label="Faca em 3D" />` for now. `Catalog.jsx` is the empty section described in Interfaces. Do not add a wrapper element around the fragment.

- [ ] **Step 9: Verify the shell**

Run `npm run dev -- --host 127.0.0.1` and open the printed URL. Expected: dark backdrop, nav with extracted logo, social links, no console errors, full-height story area and an empty catalog section. Run `npm run build`; expected exit 0.

---

### Task 2: Product data layer and mocks

**Files:**
- Create: `web/src/data/mock-products.js`, `web/src/data/categories.js`, `web/src/api/products.js`, `web/src/hooks/useProducts.js`
- Create: `web/src/data/mock-products.test.js`, `web/src/data/categories.test.js`, `web/src/api/products.test.js`
- Create: `web/.env.example`
- Modify: `web/package.json` (`"test": "vitest run"`)

**Interfaces:**
- Produces `/** @typedef {{id:number, slug:string, name:string, detail:string, price:string, image:string, category:string}} Product */`
- Produces `PRODUCTS: Product[]` and `mockProductsPage(): { count:number, next:null, previous:null, results:Product[] }`
- Produces `groupProducts(products: Product[]): Array<{ slug:string, title:string, products:Product[] }>`
- Produces `listProducts(): Promise<Product[]>`
- Produces `useProducts(): { products:Product[], status:'loading'|'success'|'error', error:Error|null, retry:() => void }`

- [ ] **Step 1: Write the failing fixture test**

`web/src/data/mock-products.test.js`:

```js
import { describe, expect, it } from 'vitest'
import { mockProductsPage } from './mock-products.js'

const LEGACY = [
  't%C3%A1bua-boi',
  't%C3%A1bua-de-corte-picanheira',
  't%C3%A1bua-de-corte-praia-azedinha',
  't-abua-picanheira-roxa',
  'avental-couro-ecol%C3%B3gico-preto-baixo-relevo',
  'bon%C3%A9-amante-da-picanha-preto',
]

describe('mockProductsPage', () => {
  const page = mockProductsPage()

  it('returns 13 unique products', () => {
    expect(page.count).toBe(13)
    expect(page.results).toHaveLength(13)
    expect(new Set(page.results.map(p => p.slug)).size).toBe(13)
  })

  it('keeps the legacy cart keys byte-for-byte', () => {
    for (const slug of LEGACY) expect(page.results.map(p => p.slug)).toContain(slug)
  })

  it('has the contract fields and all three categories', () => {
    for (const p of page.results) {
      expect(typeof p.id).toBe('number')
      expect(typeof p.name).toBe('string')
      expect(typeof p.detail).toBe('string')
      expect(typeof p.price).toBe('string')
      expect(p.price).toMatch(/^\d+\.\d{2}$/)
      expect(typeof p.image).toBe('string')
      expect(['facas', 'tabuas', 'diversos']).toContain(p.category)
    }
    expect(page.results.filter(p => p.category === 'facas')).toHaveLength(5)
    expect(page.results.filter(p => p.category === 'tabuas')).toHaveLength(4)
    expect(page.results.filter(p => p.category === 'diversos')).toHaveLength(4)
  })
})
```

Run `npm test -- src/data/mock-products.test.js`; expected FAIL because the module does not exist.

- [ ] **Step 2: Implement the fixture**

`mock-products.js` imports each image with `../../../assets/<file>` and maps it into `image`. Use exactly these 13 products, in this order:

| slug | name | detail | price | image | category |
|---|---|---|---|---|---|
| `faca-9-heineken-c-abridor-c-estojo-pix-ou-6-x-sem-jur` | Heineken com abridor | 9″ · Com estojo | 329.00 | heineken-9.png | facas |
| `faca-10-heineken-c-abridor-c-estojo-pix-ou-6-x-sem-jur` | Heineken com abridor | 10″ · Com estojo | 399.00 | heineken-10.png | facas |
| `faca-de-cabo-de-osso-8-p-6x-s-j-7` | Faca de cabo de osso | 8″ · Cabo de osso | 189.00 | cabo-de-osso.png | facas |
| `faca-desossadeira-pix-ou-6-x-sem-juros` | Faca desossadeira | Preparo de carnes | 159.00 | desossadeira.png | facas |
| `faca-time-cruzeiro-10-pol-cabo-de-resina-6x-s-j-2` | Faca Cruzeiro | 10″ · Cabo de resina | 249.00 | faca-cruzeiro.webp | facas |
| `t%C3%A1bua-boi` | Tábua Boi | Corte e serviço | 249.00 | tabua-boi.webp | tabuas |
| `t%C3%A1bua-de-corte-picanheira` | Tábua Picanheira | Corte e serviço | 219.00 | picanheira.webp | tabuas |
| `t%C3%A1bua-de-corte-praia-azedinha` | Tábua Praia Azedinha | Corte e serviço | 179.00 | azedinha.webp | tabuas |
| `t-abua-picanheira-roxa` | Tábua Picanheira Roxa | Corte e serviço | 199.00 | picanheira-roxa.webp | tabuas |
| `avental-couro-ecol%C3%B3gico-preto-baixo-relevo` | Avental preto | Couro ecológico | 149.00 | avental.webp | diversos |
| `kit-garra-de-urso-prata-com-base` | Garra de urso prata | Com base | 119.00 | garra.webp | diversos |
| `grelha-argentina` | Grelha argentina | Para churrasqueira | 199.00 | grelha.webp | diversos |
| `bon%C3%A9-amante-da-picanha-preto` | Boné Amante da Picanha | Preto | 59.00 | bone-preto.webp | diversos |

`id` runs 1–13 in this order. `mockProductsPage()` returns `{ count: PRODUCTS.length, next: null, previous: null, results: PRODUCTS }`. Run the test again; expected PASS.

- [ ] **Step 3: Write the failing grouping test**

`web/src/data/categories.test.js`:

```js
import { expect, it } from 'vitest'
import { groupProducts } from './categories.js'

it('uses the fixed category order and puts unknown slugs last', () => {
  const products = [
    { slug: 'c', category: 'diversos' },
    { slug: 'b', category: 'facas' },
    { slug: 'd', category: 'outra' },
    { slug: 'a', category: 'facas' },
  ]
  const groups = groupProducts(products)
  expect(groups.map(g => g.slug)).toEqual(['facas', 'diversos', 'outra'])
  expect(groups[0].title).toBe('Facas')
  expect(groups[0].products.map(p => p.slug)).toEqual(['b', 'a'])
  expect(groups[2].title).toBe('outra')
})
```

Run `npm test -- src/data/categories.test.js`; expected FAIL.

- [ ] **Step 4: Implement `categories.js`**

Export `CATEGORIES = [{ slug: 'facas', title: 'Facas' }, { slug: 'tabuas', title: 'Tábuas' }, { slug: 'diversos', title: 'Diversos' }]` and `groupProducts` preserving product order inside each group. Known groups come first in `CATEGORIES` order; any unknown category follows, titled by its slug. Run the test; expected PASS.

- [ ] **Step 5: Write the failing service test**

`web/src/api/products.test.js`:

```js
import { afterEach, expect, it, vi } from 'vitest'
import { listProducts } from './products.js'

afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals() })

it('returns mocks by default', async () => {
  vi.stubEnv('VITE_USE_MOCKS', 'true')
  await expect(listProducts()).resolves.toHaveLength(13)
})

it('unwraps a DRF page when mocks are off', async () => {
  vi.stubEnv('VITE_USE_MOCKS', 'false')
  vi.stubEnv('VITE_API_URL', '/api/produtos/')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
    ok: true,
    json: async () => ({ results: [{ slug: 'x' }] }),
  }))
  await expect(listProducts()).resolves.toEqual([{ slug: 'x' }])
  expect(fetch).toHaveBeenCalledWith('/api/produtos/')
})

it('throws on a failed response', async () => {
  vi.stubEnv('VITE_USE_MOCKS', 'false')
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 500 }))
  await expect(listProducts()).rejects.toThrow('Falha ao carregar produtos')
})
```

Run `npm test -- src/api/products.test.js`; expected FAIL.

- [ ] **Step 6: Implement `products.js` and `useProducts.js`**

`products.js` walks the mock page with a ~120 ms delay (`await new Promise(r => setTimeout(r, 120))`) and otherwise fetches `import.meta.env.VITE_API_URL ?? '/api/produtos/'`, throwing exactly `Falha ao carregar produtos` on a non-OK response, returning `Array.isArray(data) ? data : data.results`.

`useProducts.js` returns the interface above. On each `attempt` it sets `status: 'loading'`, calls `listProducts()`, and on resolution sets success or error unless the effect was cancelled. `retry` increments `attempt`.

Write `web/.env.example`:

```
VITE_USE_MOCKS=true
VITE_API_URL=/api/produtos/
```

- [ ] **Step 7: Verify**

Run `npm test`; expected 3 test files pass. Run `npm run build`; expected exit 0. The UI is unchanged because the catalog is not wired yet.

---

### Task 3: Cart context and dialog

**Files:**
- Create: `web/src/lib/cart.js`, `web/src/lib/cart.test.js`, `web/src/lib/CartContext.jsx`, `web/src/components/CartDialog.jsx`
- Modify: `web/src/components/Nav.jsx`, `web/src/App.jsx`, `web/src/styles.css` (one status rule)

**Interfaces:**
- Produces `CART_STORAGE_KEY = 'amante-da-picanha.cart.v1'`
- Produces `priceCents(price: string): number`, `formatBRL(price: string): string`, `formatCents(cents: number): string`, `subtotalCents(products: Product[], quantities: Record<string, number>): number`, `parseStoredCart(raw: string|null): Record<string, number>`
- Produces `CartProvider({ products, productsLoaded, children })` and `useCart(): { productBySlug: Map<string,Product>, quantities: Record<string,number>, units:number, subtotalCents:number, add:(product:Product)=>void, change:(slug:string, delta:number)=>void, remove:(slug:string)=>void }`
- Consumes `useProducts` from Task 2.

- [ ] **Step 1: Write the failing cart helper test**

`web/src/lib/cart.test.js`:

```js
import { expect, it } from 'vitest'
import { formatBRL, parseStoredCart, priceCents, subtotalCents } from './cart.js'

it('converts decimal strings to cents without float drift', () => {
  expect(priceCents('329.00')).toBe(32900)
  expect(priceCents('59.90')).toBe(5990)
})

it('formats BRL and subtotals', () => {
  expect(formatBRL('329.00')).toMatch(/R\$\s?329,00/)
  const products = [
    { slug: 'a', price: '10.00' },
    { slug: 'b', price: '2.50' },
  ]
  expect(subtotalCents(products, { a: 2, b: 3, missing: 9 })).toBe(2750)
})

it('keeps only positive safe integers from storage', () => {
  expect(parseStoredCart('{"a":2,"b":0,"c":-1,"d":1.5,"e":"3"}')).toEqual({ a: 2 })
  expect(parseStoredCart('not json')).toEqual({})
  expect(parseStoredCart(null)).toEqual({})
})
```

Run `npm test -- src/lib/cart.test.js`; expected FAIL.

- [ ] **Step 2: Implement `lib/cart.js`**

`Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })` is shared by `formatBRL` and `formatCents`; `subtotalCents` ignores quantities whose slug is absent from `products`. Run the test; expected PASS.

- [ ] **Step 3: Implement `CartContext.jsx`**

Read storage with `parseStoredCart(localStorage.getItem(CART_STORAGE_KEY))` inside `useState`'s initializer (guard `localStorage` with try/catch). Persist `quantities` in an effect. Build `productBySlug` with `useMemo`. When `productsLoaded` is true, remove keys absent from `productBySlug`; this is the only automatic prune. `units` sums all stored counts; compute `subtotalCents` by passing the products array and quantities to the helper. `add` increments, `change` applies a delta, `remove` deletes. Use functional `setQuantities` updates so rapid clicks cannot use a stale count.

- [ ] **Step 4: Implement `CartDialog.jsx`**

Port the dialog markup from lines 227–236 with these changes: no `<template>`; rows render directly. Props: `{ status, onRetry }`. Read `useCart()`.

- `status === 'loading'`: `<p className="cart-status">Carregando detalhes do carrinho…</p>`.
- `status === 'error'`: `<p className="cart-status">Não foi possível carregar os detalhes do carrinho. <button type="button" onClick={onRetry}>Tentar de novo</button></p>`.
- `status === 'success'`: render `#cart-empty` with `hidden={entries.length > 0}`, the rows, and `formatCents(subtotalCents)` in `#cart-total`. Skip entries whose slug has no product in `productBySlug`; the prune effect removes them on the next commit.
- Row labels exactly: `Diminuir quantidade — {name}, {detail}`, `Aumentar quantidade — ...`, `Remover — ...`.
- Row detail line exactly: `{detail} · {formatBRL(price)} por unidade`.
- Row button attributes: `data-change="-1"`, `data-change="1"`, `data-change="remove"`; row keeps `data-product={slug}`.
- After a change, focus the same `data-change` control in the same row if it still exists. After a removal, focus the same control in the next row, else the previous/last row, else the close form button. Use a pending-focus ref plus an effect; do not query the DOM before React commits.

Add the status rule to `styles.css`:

```css
#cart .cart-status{margin-top:1rem;border-top:1px solid var(--line);padding-top:1rem;color:var(--mut)}
```

- [ ] **Step 5: Wire Nav and App**

`Nav` calls `useCart()` for `units` and renders that count in `#cart-count`; its `aria-label` is `Abrir carrinho, ${units} ${units === 1 ? 'item' : 'itens'}`. The click handler stays `document.getElementById('cart')?.showModal()`.

`App` calls `useProducts()`, wraps everything in `<CartProvider products={products} productsLoaded={status === 'success'}>`, and renders `<CartDialog status={status} onRetry={retry} />` immediately before `<main id="story" />`, matching the current document order.

- [ ] **Step 6: Verify cart behavior**

With the dev server running, seed a legacy cart and reload:

```js
localStorage.setItem('amante-da-picanha.cart.v1', JSON.stringify({
  't%C3%A1bua-boi': 2,
  't-abua-picanheira-roxa': 1,
}))
```

Expected: badge 3; dialog rows for Tábua Boi ×2 and Tábua Picanheira Roxa ×1; subtotal R$ 697,00. Increase, decrease and remove update badge, rows and total; reload keeps the result; removing all shows “Seu carrinho está vazio.”

Temporarily change the mock delay to 1500 ms and reload: badge shows 3 immediately, opening the dialog during loading shows the loading message, then rows appear.

Set `VITE_USE_MOCKS=false` and restart: catalog has no data yet (Task 4), but opening the cart shows the error and “Tentar de novo”; the seeded quantities remain in storage. Restore the mock.

---

### Task 4: Catalog, carousel and product cards

**Files:**
- Create: `web/src/lib/carousel.js`, `web/src/lib/carousel.test.js`, `web/src/components/Catalog.jsx`, `Collection.jsx`, `ProductCard.jsx`, `Footer.jsx`
- Modify: `web/src/App.jsx`, `web/src/styles.css` (catalog status rules)

**Interfaces:**
- Produces `wrapIndex(index: number, total: number): number` and `carouselPosition(index: number, current: number, total: number): 'center'|'right'|'left'|'back'`
- Produces `Catalog({ products, status, retry })`, `Collection({ slug, title, products })`, `ProductCard({ product, position, inert })`, `Footer()`
- Consumes `groupProducts`, `Product`, `useCart`, `formatBRL`.

- [ ] **Step 1: Write the failing carousel test**

`web/src/lib/carousel.test.js`:

```js
import { expect, it } from 'vitest'
import { carouselPosition, wrapIndex } from './carousel.js'

it('wraps the carousel index in both directions', () => {
  expect(wrapIndex(-1, 5)).toBe(4)
  expect(wrapIndex(5, 5)).toBe(0)
  expect(wrapIndex(7, 5)).toBe(2)
})

it('maps relative offsets to the existing data-position values', () => {
  expect(carouselPosition(0, 0, 5)).toBe('center')
  expect(carouselPosition(1, 0, 5)).toBe('right')
  expect(carouselPosition(4, 0, 5)).toBe('left')
  expect(carouselPosition(2, 0, 5)).toBe('back')
  expect(carouselPosition(0, 4, 5)).toBe('right')
  expect(carouselPosition(3, 4, 5)).toBe('left')
})
```

Run `npm test -- src/lib/carousel.test.js`; expected FAIL. Implement both functions and rerun; expected PASS.

- [ ] **Step 2: Implement `Footer.jsx`**

Copy lines 359–364 exactly. It renders inside `#catalog`, after the collections.

- [ ] **Step 3: Implement `ProductCard.jsx`**

Props `{ product, position, inert }`. Renders the existing `<article class="card">` structure with `data-position={position}` and `inert={inert ? '' : undefined}`. Image: `src={product.image}`, `alt=""`, `width="760" height="760"`, `loading="lazy"`. Price: `formatBRL(product.price)`. Button: `data-product={product.slug}`, `aria-label={\`Adicionar ao carrinho — ${product.name}, ${product.detail}\`}` and `onClick={() => add(product)}` from `useCart()`. This makes the accessible name uniform; the current page omits the detail on three cards, an intentional accessibility cleanup.

- [ ] **Step 4: Implement `Collection.jsx`**

Port the behavior from the current carousel script (lines 373–451) into React state:

- `total = products.length`; sections with fewer than 2 render the existing `.grid` without carousel classes.
- Carousel sections get `className="collection carousel"`, `aria-roledescription="carrossel"`, the `.carousel-stage` wrapper, two `.carousel-edge` buttons, the `.grid`, and `.carousel-controls` with buttons and `<span role="status">{current + 1} de {total}</span>`.
- Cards get `carouselPosition(index, current, total)` and `inert` when not current.
- Controls and edges call `wrapIndex(current ± 1, total)`; labels `Produto anterior` and `Próximo produto`.
- Arrow keys on the section wrap the index and preserve focus on the current card's product button.
- Pointer drag: start only for primary button; vertical movement cancels; horizontal movement over 7 px adds `.dragging` and sets `--drag-x` clamped to ±150 px scaled by 0.65; on pointerup, moving more than 40 px advances one card; always clean up on pointercancel and window blur. Suppress the click after a drag with a capture listener that calls `preventDefault()` and `stopPropagation()`.
- Use functional `setCurrent` updates inside the pointer handlers so the window-listener effect depends only on `carousel` and `total`, not `current`. Add an effect that clamps `current` when `total` changes.
- Attach window listeners in an effect and remove all of them on cleanup; also prevent the native `dragstart` on the track as the current page does.

- [ ] **Step 5: Implement `Catalog.jsx`**

Props `{ products, status, retry }`. Use `groupProducts` in a `useMemo`. Render `<section id="catalog" ref={ref} aria-label="Catálogo de produtos">` with:

- loading: `<p className="catalog-status" role="status">Carregando produtos…</p>`;
- error: `<p className="catalog-status" role="alert">Não foi possível carregar os produtos. <button type="button" onClick={retry}>Tentar de novo</button></p>`;
- success: one `Collection` per group, then `Footer`.

Add an `IntersectionObserver` in an effect toggling `body.catalog-open`; clean it up and remove the class on unmount.

Add to `styles.css`:

```css
#catalog .catalog-status{margin:0 0 2rem;color:var(--mut);line-height:1.6}
#catalog .catalog-status button{min-height:44px;padding:0 .85rem;border:1px solid var(--line);border-radius:.45rem;background:var(--surface);color:var(--fg);font:inherit;cursor:pointer}
```

- [ ] **Step 6: Wire `App.jsx`**

Replace the placeholder `Catalog` with `<Catalog products={products} status={status} retry={retry} />`. Keep `CartDialog` before `main#story`.

- [ ] **Step 7: Verify the catalog**

Run `npm run dev`. Expected: 5 facas, 4 tábuas, 4 diversos; exact names, details and prices; facas carousel opens with Heineken 9″; arrows, status text, arrow keys and drag work. Dragging past a card and releasing over a button must not add that product. Clicking “+ carrinho” updates the badge; `body.catalog-open` appears when the catalog intersects. Resize below 700 px and confirm the mobile layout still applies.

---

### Task 5: Three.js scene

**Files:**
- Create: `web/src/scene/knife-scene.js`
- Modify: `web/src/components/KnifeScene.jsx`

**Interfaces:**
- Produces `initKnifeScene({ canvas, logoSrc, finishSrc }): () => void`. It must return a cleanup function even when WebGL or `THREE` is unavailable (after adding `nogl`, return a function that removes it).

- [ ] **Step 1: Port the scene code**

Move lines 458–693 into `initKnifeScene`. Apply exactly these substitutions and no camera/geometry changes:

- remove the IIFE wrapper and `const canvas = document.getElementById('gl')`; use the parameter;
- if `!window.THREE` or renderer construction throws, add `document.body.classList.add('nogl')` and return `() => document.body.classList.remove('nogl')`;
- replace `document.getElementById('finish').src` with `finishSrc`;
- replace `document.querySelector('.logo img').src` with `logoSrc`;
- name the scroll, pointermove, resize, match-media, scroll-cue click and `nav .links` handlers so cleanup can remove them;
- keep the `surfaceMesh` data, camera paths, springs, dust, chapter logic, glint and `#z` readout unchanged.

- [ ] **Step 2: Add resize observation and cleanup**

Add `const catalogObserver = new ResizeObserver(readScroll); catalogObserver.observe(catalog);` so catalog growth after the mock resolves recomputes the clip path. Keep the animation frame id from `requestAnimationFrame`.

Cleanup must: cancel the frame, remove every listener, disconnect the catalog `ResizeObserver`, remove `cutting` and `nogl` from `document.body`, reset `#catalog` transform/clip-path/opacity and `#gl` opacity, then dispose materials, geometries, textures and the renderer. Use a `Set` for textures/materials to avoid double disposal.

- [ ] **Step 3: Mount from React**

`KnifeScene.jsx` imports `logo` and `finish` from `../../../assets/logo.png` and `../../../assets/finish.webp`, keeps the canvas ref, and in `useEffect(() => initKnifeScene({ canvas: ref.current, logoSrc: logo, finishSrc: finish }), [])` returns the cleanup. The canvas keeps `id="gl"` and its aria-label.

- [ ] **Step 4: Compare against the current page**

Start both servers:

```bash
python3 -m http.server 8899
cd web && npm run dev -- --host 127.0.0.1 --port 5173
```

Create a temporary same-origin iframe harness on each server (put `frame.html` in the repo root and in `web/public/`, then delete both after):

```html
<style>html,body{margin:0}</style>
<iframe id="p" src="/" style="width:1280px;height:800px;border:0"></iframe>
<script>
  const p = document.getElementById('p')
  p.onload = () => {
    const f = p.contentWindow
    p.contentDocument.documentElement.style.scrollBehavior = 'auto'
    const story = p.contentDocument.getElementById('story')
    const q = Number(new URLSearchParams(location.search).get('scroll') || 0)
    f.scrollTo(0, q * (story.offsetHeight - f.innerHeight))
  }
</script>
```

In `web/public/frame.html`, keep `src="/"`. In the root copy, change the iframe `src` to `/FERRO%20%E2%80%94%20Chef%E2%80%99s%20Knife%20No.%207.html`. Capture both pages at `scroll=0`, `0.5`, `0.9`, 1280×800:

```bash
google-chrome --headless=new --enable-unsafe-swiftshader --hide-scrollbars \
  --window-size=1280,800 --virtual-time-budget=8000 \
  --screenshot=/tmp/opencode/react-05.png \
  'http://127.0.0.1:5173/frame.html?scroll=0.5'
google-chrome --headless=new --enable-unsafe-swiftshader --hide-scrollbars \
  --window-size=1280,800 --virtual-time-budget=8000 \
  --screenshot=/tmp/opencode/current-05.png \
  'http://127.0.0.1:8899/frame.html?scroll=0.5'
```

Compare knife framing, chapter overlays, catalog cut/glint, typography and backdrop. Expected: no visible regression; if a layer differs, fix the port before moving on. `compare -metric AE react-05.png current-05.png /tmp/opencode/diff-05.png` can locate differences, but 3D float/dust makes a zero diff unrealistic.

- [ ] **Step 5: Check failure modes**

- StrictMode: load dev, watch the console for duplicate-scene warnings or context-loss errors; scroll through all chapters; the scene still renders after HMR.
- Slow catalog: temporarily set the mock delay to 2000 ms, load, immediately scroll to the bottom of the story, and wait. Expected: no stale clip path; the catalog cut matches after the products appear.
- No WebGL: run Chrome with `--disable-webgl`; expected `body.nogl`, catalog visible with its extra top padding, no render loop.
- Reduced motion: run Chrome with `--force-prefers-reduced-motion`; expected no float, dust or glint animation; chapters still appear.
- Mobile: 390×844 viewport; expected the portrait framing and mobile chapter layout from the current page.

---

### Task 6: README and final verification

**Files:**
- Create: `web/README.md`
- Modify: `docs/superpowers/specs/2026-12-05-facas-react-design.md` (status to `implemented` after the checks pass)

- [ ] **Step 1: Write `web/README.md`**

Cover: `npm install`, `npm run dev`, `npm test`, `npm run build`, `npm run preview`; the mock/API switch (`VITE_USE_MOCKS`, `VITE_API_URL`, `/api` proxy to port 8000); the DRF response shape; the legacy slug warning (“the serializer must return these exact IDs”); the deployment assumption (root/same-origin, with `base` to change if served under a subpath); and the fact that the app no longer opens from `file://`.

- [ ] **Step 2: Run the full test and build suite**

```bash
cd web
npm test
npm run build
npm run preview -- --host 127.0.0.1
```

Expected: all tests pass, build exits 0, and the preview URL serves the page with working assets.

- [ ] **Step 3: Run the acceptance checks**

- Screenshots at 0, 0.5 and 0.9 versus the original page.
- Catalog counts, names, details and prices match the table in Task 2.
- Carousel: arrows, status, arrow keys, drag threshold, no accidental add after drag.
- Cart: seeded legacy cart shows 3 units and R$ 697,00; add/decrease/remove/reload; failure state keeps the cart and offers retry; loading state visible with the slow mock.
- Reduced motion, no-WebGL, mobile viewport, StrictMode.
- Open `FERRO — Chef’s Knife No. 7.html` again; expected unchanged behavior.

- [ ] **Step 4: Mark the spec implemented**

Change the spec status line to `Status: implemented` and note any deviations in a short “Implementation notes” section. If any check fails, fix the code, rerun the failing check, and only then update the status.

---

## Self-Review

- **Spec coverage:** all goals and verification items map to Tasks 1–6. The mock/API switch, legacy slugs, cart failure behavior, root/same-origin assumption, dropped GLB scripts and dropped `file://` support are implemented or documented.
- **Step scan:** every step names the file/signature/test or the exact check; no TBD steps.
- **Type consistency:** `Product`, `groupProducts`, `listProducts`, `useProducts`, `CartProvider`, `useCart`, `wrapIndex`, `carouselPosition` and component props are used with the same names and shapes in every task.
- **Review Focus:** legacy slugs (Tasks 2 and 3), StrictMode (Task 5), async catalog (Task 5 ResizeObserver + slow-mock check), failed API with a saved cart (Task 3), drag edge cases (Task 4).
- **Proportion:** long code stays in the current HTML; the plan references exact line ranges and records only the decisions, fixtures and substitutions.
