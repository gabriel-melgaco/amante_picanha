# Facas page in React, ready for a Django REST API

Date: 2026-12-05
Status: implemented
Approach: React app with the existing Three.js scene preserved (option 1)

## Why

`FERRO — Chef’s Knife No. 7.html` is a static, single-file page: markup, CSS,
the Three.js scroll story, the catalog and the cart all live in one 372 KB
HTML file. The catalog is hardcoded markup, so the shop cannot come from a
backend.

The user wants the page running as a React app, prepared to consume a Django
REST Framework API in the future, and using mocked data now. The visual
result, copy, scroll story and 3D scene must stay as they are.

## What exists

| File | Role |
|---|---|
| `FERRO — Chef’s Knife No. 7.html` | the whole page: DOM, CSS, carousel, cart, Three.js scene, procedural knife |
| `assets/*.png`, `assets/*.webp` | product photos, logo (embedded base64 in the HTML), finish texture (embedded base64), barbecue background |
| `assets/cart.js` | cart logic, independent from the page; persists to `localStorage` |
| `assets/knife-no7.glb`, `assets/knife-no7.glb.js` | GLB model and base64 wrapper; scripts are loaded but **not used** by the current page, which still renders the procedural knife |
| `docs/superpowers/specs/2026-11-21-knife-glb-design.md` | approved-pending design to replace the procedural knife; not implemented |

There is no npm project and no package manifest. The Git repository was initialized on `develop`; this work runs in the `facas-react` worktree.

## Goals

1. A Vite + React app under `web/` that renders the same page: same markup
   order, CSS, copy, camera path, scroll chapters, catalog, carousel, cart,
   reduced-motion behavior and no-WebGL fallback.
2. Product data comes from one service, `listProducts()`. It returns mocked
   data today and calls the DRF endpoint tomorrow. Components never import
   mock data directly.
3. The mock response mirrors the DRF list response (paginated object with
   `results`), so the switch is configuration, not a rewrite.
4. The cart is React state, keeps the same `localStorage` key and behavior,
   and computes totals from the product data.
5. The original HTML file stays untouched as reference and fallback.
6. `npm run dev`, `npm test`, `npm run build` and `npm run preview` work.

## Non-goals

- Changing copy, layout, palette, product order, camera path or scroll
  behavior.
- Real checkout, authentication, product detail pages, stock or admin.
- React Three Fiber or a Three.js upgrade. The scene stays on r128 globals.
- MSW, a mock server, React Query, Redux or a router. One page, one data hook.
- Making the page work from `file://`. The React app requires a dev server or
  a static server for the build.
- Wiring the GLB model. The current page does not use it; the React app keeps
  the procedural knife exactly as it renders today.

## Anti-goals

- Product data existing twice: once in JSX and once in mocks.
- A failed mock/API request taking down the whole page.
- API URLs or mock flags scattered through components.
- Visual regressions in the 3D story caused by the migration.
- Carrying dead code and unused scripts into the new app just because the old
  HTML had them.

## Approaches considered

1. **React with the existing Three.js scene preserved (chosen).** Vite + React
   renders the page as components; the imperative scene/scroll code moves into
   one module behind `useEffect`. Catalog, carousel and cart become React. The
   data layer is mockable. Lowest visual risk, and the future API surface is
   defined now.
2. **React Three Fiber.** Rewrite the scene declaratively. More idiomatic and
   easier to extend later, but it would replace a working camera path, scroll
   logic and procedural mesh, with high regression risk. Not justified by the
   request.
3. **React islands over the current HTML.** Vite serves the existing page and
   React mounts only the catalog and cart. Fastest, but it stays a hybrid, the
   page is not really a React app, and it does not prepare the rest of the page
   for future work.

The user chose 1.

## Design

### Project layout

```
web/
  index.html                 # lang pt-BR, fonts, three.min.js CDN, #root
  package.json               # react, react-dom, vite, @vitejs/plugin-react, vitest
  vite.config.js             # react plugin, fs.allow for ../assets, /api proxy
  .env.example
  README.md
  src/
    main.jsx
    App.jsx
    styles.css               # current <style> block, plus status/loading states
    api/products.js          # listProducts(): mocks or DRF
    data/mock-products.js    # the 13 products, imports local images
    data/categories.js       # slug -> display title, order
    hooks/useProducts.js
    lib/cart.js              # pure price/subtotal helpers
    lib/CartContext.jsx
    scene/knife-scene.js     # imperative Three.js + scroll, exported init()
    components/
      SvgDefs.jsx
      Backdrop.jsx
      Nav.jsx
      Socials.jsx
      Chapters.jsx
      KnifeScene.jsx
      Catalog.jsx
      Collection.jsx
      ProductCard.jsx
      CartDialog.jsx
      Footer.jsx
```

The app imports images from the existing root `assets/` folder. Vite config
allows reads outside the app root. Two base64 images currently embedded in
the HTML are extracted once to real files:

- `assets/logo.png` (nav logo, also the engraving stamp in the scene)
- `assets/finish.webp` (steel finish texture for the procedural knife)

The current HTML also loads `GLTFLoader.js` and `knife-no7.glb.js` without
using them. The React app does not carry those two scripts. `three.min.js`
r128 stays a CDN script in `index.html`, so the scene code keeps using the
global `THREE`.

### Data contract

`GET {VITE_API_URL}` (default `/api/produtos/`) returns a DRF paginated list:

```json
{
  "count": 13,
  "next": null,
  "previous": null,
  "results": [
    {
      "id": 1,
      "slug": "faca-9-heineken-c-abridor-c-estojo-pix-ou-6-x-sem-jur",
      "name": "Heineken com abridor",
      "detail": "9″ · Com estojo",
      "price": "329.00",
      "image": "http://localhost:8000/media/produtos/heineken-9.png",
      "category": "facas"
    }
  ]
}
```

- `price` is a decimal string, matching DRF `DecimalField`. The UI converts to
  cents with `Math.round(Number(price) * 100)` for totals and formats with
  `Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' })`.
- `image` is a ready-to-use URL. Mocks use Vite imports of the local files;
  DRF will return absolute media URLs. Components do not build image paths.
- `category` is a slug. `data/categories.js` maps known slugs to section
  titles (`facas` → Facas, `tabuas` → Tábuas, `diversos` → Diversos) and keeps
  the current section order. Unknown slugs are grouped last using the slug as
  the title, so new categories do not break the page.
- `slug` is the historical cart identifier and the API must return it
  verbatim. Do not normalize percent-encoded accents and do not fix the
  existing `t-abua-picanheira-roxa` typo. The six affected IDs are
  `t%C3%A1bua-boi`, `t%C3%A1bua-de-corte-picanheira`,
  `t%C3%A1bua-de-corte-praia-azedinha`, `t-abua-picanheira-roxa`,
  `avental-couro-ecol%C3%B3gico-preto-baixo-relevo` and
  `bon%C3%A9-amante-da-picanha-preto`. This keeps carts saved by the current
  page valid after the migration. The DRF serializer must expose these exact
  strings.
- A plain array response is also accepted; `listProducts()` unwraps
  `results ?? data`. Pagination controls are out of scope; the page shows the
  first page returned.

`src/api/products.js`:

```js
export async function listProducts() {
  if (import.meta.env.VITE_USE_MOCKS !== 'false') return mockPage().results;
  const res = await fetch(import.meta.env.VITE_API_URL ?? '/api/produtos/');
  if (!res.ok) throw new Error('Falha ao carregar produtos');
  const data = await res.json();
  return Array.isArray(data) ? data : data.results;
}
```

`mockPage()` returns the full paginated object after a short delay (~120 ms)
so loading states are exercised. `VITE_USE_MOCKS` defaults to true. The Vite
dev server proxies `/api` to `http://localhost:8000`, so local DRF needs no
CORS change in development.

A JSDoc `Product` typedef carries the contract; the app stays JavaScript,
matching the existing code. No TypeScript migration in this change.

### Loading and error states

`useProducts()` exposes `{ products, status, error, retry }`. `Catalog` shows:

- loading: a short “Carregando produtos…” line in the catalog area;
- error: “Não foi possível carregar os produtos.” plus a “Tentar de novo”
  button;
- success: the three collections, unchanged.

Nav, the 3D scene and chapters render regardless. The scene queries `#catalog`
on scroll, so it tolerates the catalog growing after the mock delay.

Cart behavior while data is unavailable:

- the badge shows the stored unit count as soon as `localStorage` is read,
  because quantities do not depend on product data;
- while products load, the dialog shows “Carregando detalhes do carrinho…”;
- if loading fails, the dialog shows a message and “Tentar de novo”, keeping
  the stored quantities;
- storage is never cleared automatically, and unknown slugs are pruned only
  after a successful products response. A failed request must not destroy a
  saved cart.

### Components and behavior parity

- **SvgDefs / Backdrop / Nav / Socials / Chapters / Footer**: markup moved
  as-is, with `class` → `className` and SVG attribute case fixed. IDs and
  classes stay identical so the existing CSS applies unchanged.
- **KnifeScene**: renders `<canvas id="gl">`. Its effect calls
  `initKnifeScene()` from `scene/knife-scene.js` with the canvas element, the
  logo URL and the finish URL. The scene module holds the current setup,
  camera path, springs, dust, responsive resize, scroll handling, tip
  alignment, chapter fades, glint and `#z` readout, unchanged. It returns a
  cleanup that cancels the animation frame, removes listeners (scroll,
  pointermove, resize, matchMedia), removes the `cutting`/`nogl` body classes
  and disposes renderer, materials, geometries and textures. This matters
  because React StrictMode mounts the effect twice in development.
- The scene keeps the procedural knife and the current fallback behavior if
  WebGL is unavailable. No GLB.
- **Catalog / Collection / ProductCard**: collections are grouped from
  `products`; each section uses the existing markup and CSS. The carousel is
  a React state component reproducing current behavior: control buttons with
  “N de M” status, previous/next, arrow-key navigation with focus retained on
  the product button, pointer drag with a 40 px threshold, click suppression
  after drag, and the existing `data-position` values (`center`, `right`,
  `left`, `back`). Sections with fewer than two products render as a plain
  grid. Non-current cards are inert, as today.
- `IntersectionObserver` toggles `body.catalog-open` as today.
- **Cart**: `CartContext` keeps `{ slug: count }`, persists under
  `amante-da-picanha.cart.v1`, validates stored slugs once products load, and
  exposes `add`, `change`, `remove`, `units`, `subtotalCents`. Keys are the
  legacy slugs from the data contract, verbatim, so old carts survive.
  `CartDialog` renders the current dialog markup and rows directly (no
  `<template>`), with the same labels, subtotal text, empty state, `aria-live`
  count and focus behavior after row changes. `#cart-open` calls `showModal()`.
- Cart math lives in `lib/cart.js` as pure functions so it can be tested.

### CSS

The whole current `<style>` block moves to `src/styles.css`. Additions are
limited to loading/error status styles matching the palette. No existing rule
should need to change; if one does, that is a visual regression to explain.
The barbecue background URL is rewritten to the root asset path
(`../../assets/picanha-na-brasa.webp`) so Vite resolves and hashes it from
`web/src/styles.css`.

### Tests

Vitest, one test file per pure unit:

- `mock-products`: 13 results, unique slugs, required fields, all three
  categories present, and the six legacy slugs (percent-encoded and the
  `t-abua-picanheira-roxa` typo) preserved byte-for-byte.
- `lib/cart`: decimal-string to cents, subtotal with quantities, zero/empty
  cases.

React components and the 3D scene are verified by browser screenshots, not
unit tests.

### Verification

1. `npm install` and `npm run dev` start cleanly.
2. Headless Chrome screenshots of the React page and the current HTML at the
   same 1280×800 viewport and story positions (0, 0.5, 0.9 of `#story`).
   Compare knife framing, chapter overlays, catalog clip/glint and fonts.
3. Catalog shows 5 facas, 4 tábuas, 4 diversos with current names, details and
   prices; carousel arrows, drag and arrow keys work.
4. Cart: add, increase, decrease, remove, reload persistence, count and
   subtotal. Seed `localStorage` with a legacy encoded slug and confirm the
   item survives.
5. Reduced motion: no float/dust/glint animation; page still navigable.
6. Simulate a failed request (temporarily set `VITE_USE_MOCKS=false`); catalog
   error state and retry appear; nav and scene still work; the stored cart is
   intact and the dialog offers “Tentar de novo” without clearing it.
7. `npm test` and `npm run build` pass; `npm run preview` serves the built
   page.
8. Original `FERRO — Chef’s Knife No. 7.html` still opens and behaves as
   before.

## Decisions made

- Approach 1, not R3F or islands.
- JavaScript + JSDoc for the API contract, no TypeScript.
- Mocks live in the service module, not MSW or a fake server.
- App under `web/`; original HTML untouched.
- Product `price` travels as a decimal string; cents only inside cart math.
- Mock and API return the DRF paginated shape; only the first page is shown.
- The unused GLB wrapper and GLTFLoader script are not carried over.
- `file://` support is deliberately dropped; serving is required.
- Cart keys keep the legacy slugs from the current page, including
  percent-encoded accents and the existing typo. The DRF serializer must
  return them unchanged.
- Cart data is never cleared on load failure; unknown slugs are pruned only
  after a successful products response.
- Deployment assumption: root/same-origin. If the app is later served under a
  subpath (e.g. `/loja/` by Django), set Vite `base`, the API URL and check
  generated asset URLs then. The imported images and scene textures follow
  Vite's base automatically; only the explicit URLs need review.

## Left to the builder

- Exact extraction method for `logo.png` and `finish.webp`.
- Carousel pointer/drag implementation details.
- Depth of Three.js disposal on unmount.
- Mock delay value and fixture ordering.
- Test file layout and exact assertions.
- Vite `server.fs.allow` and proxy configuration details.

## Implementation notes

- Product buttons use one uniform accessible label that includes the detail:
  `Adicionar ao carrinho — {name}, {detail}`, on every card. The original page
  omitted the detail for a few products; this is a small accessibility
  improvement with no visual change.
- The catalog fetches only the first DRF page. If a saved cart item is not in
  that page's `results`, the successful response makes its slug unknown and
  the cart prunes it. This is an accepted scope limit, documented in
  `web/README.md`; pagination is not implemented.
- No favicon is shipped. Browsers may request `/favicon.ico` and log a 404;
  the original page behaves the same way. Cosmetic and accepted.
- `npm run lint` exits 0 with four warnings caused by the specified design:
  three `react(set-state-in-effect)` warnings (`useProducts` loading reset,
  `CartContext` prune effect, `Collection` clamp effect) and one
  `react(only-export-components)` warning for `useCart` sharing
  `CartContext.jsx` with the provider. Accepted; tests and build are clean.
- Non-current cards pass `inert` as a boolean. React 19 rejects the
  empty-string form of a boolean attribute; the intended behavior is
  preserved (center card `inert === false`, all others `true`).
- Final checks on 2026-12-05: `npm test` 5 files / 12 tests passed,
  `npm run build` exited 0, `npm run preview` served the built page and
  assets, and the cart, failure, reduced-motion, no-WebGL, mobile and
  StrictMode checks were reproduced on the final head.
