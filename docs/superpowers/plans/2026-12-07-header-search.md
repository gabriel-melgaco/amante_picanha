# Header Search → Product Carousel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A subtle search field in the header that jumps straight to the matching product's carousel — scrolling to its category section and advancing the carousel to the exact product.

**Architecture:** Pure matching function `searchProducts(products, query)` (vitest-tested, accent/case-insensitive). `App` runs it on submit and holds `{ query, result }`; the miss feeds back to `Nav` (inline message), the hit flows through `Catalog` to the matching `Collection`, which scrolls into view and sets its carousel index.

**Tech Stack:** React 19, existing `styles.css`, vitest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-07-header-search-design.md`

## Global Constraints

- pt-BR copy verbatim: input `aria-label="Buscar produtos"`, placeholder `Buscar produtos…`, miss message `Não encontramos “{query}”` (curly quotes).
- Match normalization: lowercase + `String.normalize('NFD')` with diacritics stripped, both sides.
- No new npm dependencies; pure vitest for the matcher, no component-render test infra.
- Colors only from CSS vars (`--surface`, --mut`, `--fg`, `--line`).

## Review Focus

- Accented vs plain input both ways ("tábua" ↔ "tabua", "bone" ↔ "Boné") → normalize both sides (Task 1 tests).
- Repeat identical search must re-trigger the jump → App always creates a new `{ query, result }` object (Task 2).
- Empty/whitespace query is a no-op, not a miss (Task 1 test returns null; Task 2 App guards `query.trim()`).
- Hit for a single-product category (no carousel) must scroll without index math breaking (Task 2: `findIndex` guard `index >= 0`; `setCurrent` only when product found).
- Products still loading/failed → search over `[]` → miss message, no crash (covered by matcher returning null; Task 2 wiring inherits).

---

### Task 1: Pure matcher `searchProducts`

**Files:**
- Create: `web/src/lib/search.js`
- Test: `web/src/lib/search.test.js`

**Interfaces:**
- Produces: `searchProducts(products: Product[], query: string) -> { slug: string, productSlug?: string } | null` — `slug` is the category to jump to; `productSlug` present only on product-name matches. Product name matches take priority over category matches (first match in list order).

- [ ] **Step 1: Write the failing tests**

`web/src/lib/search.test.js`, using a small literal product array (2-3 items) rather than importing mock data:

```js
import { expect, it } from 'vitest'
import { searchProducts } from './search.js'

const products = [
  { slug: 'a-1', name: 'Tábua Picanheira', category: 'tabuas' },
  { slug: 'b-1', name: 'Boné Amante da Picanha', category: 'diversos' },
]

it('finds a product ignoring case and accents, both directions', () => {
  expect(searchProducts(products, 'tAbUa')).toEqual({ slug: 'tabuas', productSlug: 'a-1' })
  expect(searchProducts(products, 'bone')).toEqual({ slug: 'diversos', productSlug: 'b-1' })
})

it('matches a category title, without productSlug', () => {
  expect(searchProducts(products, 'DIVERSOS')).toEqual({ slug: 'diversos' })
})

it('prefers the first product match over a category match', () => {
  const result = searchProducts(products, 'picanheira') // product 1 matches, category 'tabuas' doesn't but product wins anyway
  expect(result).toEqual({ slug: 'tabuas', productSlug: 'a-1' })
})

it('returns null when nothing matches', () => {
  expect(searchProducts(products, 'pizza')).toBeNull()
})

it('treats empty or whitespace-only query as null', () => {
  expect(searchProducts(products, '   ')).toBeNull()
  expect(searchProducts(products, '')).toBeNull()
})
```

Note: category matching uses the real `CATEGORIES` from `../data/categories.js` (facas/tabuas/diversos) — a plain-title `includes` match on the normalized query.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd web && npx vitest run src/lib/search.test.js`
Expected: FAIL — `./search.js` does not exist.

- [ ] **Step 3: Implement `searchProducts` in `web/src/lib/search.js`**

Normalize helper (lowercase + NFD strip diacritics) internal to the file. Order: empty → null; product-name `includes` scan; category title/slug scan; null. Import `CATEGORIES` from `../data/categories.js` for titles.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd web && npx vitest run src/lib/search.test.js`
Expected: PASS (5 tests).

- [ ] **Step 5: Full suite + commit**

Run: `cd web && npm test && npm run lint`
Expected: 20/20 passing, lint clean.

```bash
git add web/src/lib/search.js web/src/lib/search.test.js
git commit -m "feat: add product search matcher for header search"
```

---

### Task 2: Nav search field wired to the carousel jump

**Files:**
- Modify: `web/src/components/Nav.jsx` (search form + miss message)
- Modify: `web/src/App.jsx` (search state + wiring)
- Modify: `web/src/components/Catalog.jsx` (pass `searchHit` through)
- Modify: `web/src/components/Collection.jsx` (section ref + jump effect)
- Modify: `web/src/styles.css` (subtle input styles)

**Interfaces:**
- Consumes: `searchProducts` from Task 1 (exact signature above).
- Produces: `Nav({ onSearch, search })` — `onSearch(query)` called on submit; `search` is `{ query, result } | null`.
- Produces: `Catalog({ products, status, retry, searchHit })` and `Collection({ slug, title, products, searchHit })` — `searchHit` is the non-null `searchProducts` result.

- [ ] **Step 1: App state and wiring**

Import `searchProducts`; add `const [search, setSearch] = useState(null)`; handler `handleSearch(query)` that returns early when `!query.trim()` and otherwise calls `setSearch({ query, result: searchProducts(products, query) })` — always a new object so repeat searches re-trigger. Pass `onSearch={handleSearch}` and `search={search}` to `Nav`; pass `searchHit={search?.result}` to `Catalog`.

- [ ] **Step 2: Nav search form**

Between the links and the cart button: `<form role="search" onSubmit>` with a `<input type="search">` (`aria-label="Buscar produtos"`, placeholder `Buscar produtos…`) and a small magnifier `<svg>`; submit calls `onSearch(inputValue)` and blurs or keeps focus per natural behavior. Below/beside, miss feedback: `{search && !search.result && <p role="status">Não encontramos “{search.query}”</p>}` (curly quotes, verbatim copy).

- [ ] **Step 3: Catalog pass-through and Collection jump**

`Catalog` forwards `searchHit` to every `Collection`. In `Collection`, add a ref on the `<section>` and:

```jsx
useEffect(() => {
  if (!searchHit || searchHit.slug !== slug) return
  sectionRef.current?.scrollIntoView({ behavior: 'smooth' })
  if (!searchHit.productSlug) return
  const index = products.findIndex(p => p.slug === searchHit.productSlug)
  if (index >= 0) setCurrent(index)
}, [searchHit, slug, products])
```

- [ ] **Step 4: CSS**

`.nav-search` subtle: background `var(--surface)`, 1px `var(--line)` border, rounded, small height, `width` ~140px transitioning to ~220px on `:focus-within`; magnifier icon in `var(--mut)`; miss `<p>` small, `var(--mut)`. Fits the existing nav layout without pushing the cart button off on mobile (test at 360px width; allow the form to shrink).

- [ ] **Step 5: Verify**

Run: `cd web && npm test && npm run lint && npm run build`
Expected: 20/20 passing, lint clean, build ok.

- [ ] **Step 6: Manual visual check**

`cd web && npm run dev`: type "picanheira" → Enter → page scrolls to Tábuas and the carousel lands on Tábua Picanheira; type "bone" → Boné Amante da Picanha in Diversos; type "pizza" → inline `Não encontramos “pizza”`; repeat same search re-jumps; empty input + Enter does nothing.

- [ ] **Step 7: Commit**

```bash
git add web/src/components/Nav.jsx web/src/App.jsx web/src/components/Catalog.jsx web/src/components/Collection.jsx web/src/styles.css docs/superpowers/specs/2026-12-07-header-search-design.md docs/superpowers/plans/2026-12-07-header-search.md
git commit -m "feat: add header search that jumps to the matching product carousel"
```
