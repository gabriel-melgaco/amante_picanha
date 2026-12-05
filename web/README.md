# Facas page (React)

Vite + React port of `FERRO — Chef’s Knife No. 7.html`. The original HTML file
stays at the repository root, untouched, as the reference page.

Node.js `^22.12.0 || ^24.0.0 || >=26.0.0` is required (Vitest 5; the odd
23 and 25 releases are excluded). Node 24 LTS is recommended.

## Commands

```bash
cd web
npm install
npm run dev        # http://localhost:5173
npm test           # Vitest unit tests
npm run build      # production build in web/dist
npm run preview    # serves web/dist, default http://localhost:4173
```

Run `npm run build` before `npm run preview`. `npm run lint` is also available.

## Mock data or the API

The app uses mocks by default. Copy `.env.example` to `.env.local` and edit it
(or set the variables in the shell):

```dotenv
VITE_USE_MOCKS=true
VITE_API_URL=/api/produtos/
```

- `VITE_USE_MOCKS` defaults to true. Only the exact string `false` switches to
  the API; any other value keeps the mocks.
- `VITE_API_URL` defaults to `/api/produtos/`.
- `npm run dev` and `npm run preview` proxy `/api` to
  `http://localhost:8000` (the preview server inherits `server.proxy`), so a
  local DRF server needs no CORS change. A plain static production server has
  no proxy: production must serve the API from the same origin (see
  Deployment).
- Restart the dev server after changing an environment variable.

## API response

`GET {VITE_API_URL}` must return a DRF paginated object or a plain array:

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

- `price` is a decimal string, as DRF returns for `DecimalField`. The UI
  converts it to integer cents for both formatting (`formatBRL` calls
  `priceCents`; cards and per-unit cart rows use it) and cart totals.
- `image` must be a ready-to-use URL. The page does not build image paths.
- `category` is a slug: `facas`, `tabuas` or `diversos`. Unknown slugs are
  grouped at the end using the slug as the section title.
- A plain array of product objects is also accepted instead of the paginated
  object.
- Only the first page is requested. The app does not follow `next` (see
  Pagination limitation).

## Legacy slugs: the serializer must return these exact IDs

`slug` is the cart storage key. Carts saved by the original page must keep
working, so the DRF serializer must expose the legacy slugs byte-for-byte: no
percent-decoding, no accent normalization and no typo fixes. These six are the
easy ones to break:

```
t%C3%A1bua-boi
t%C3%A1bua-de-corte-picanheira
t%C3%A1bua-de-corte-praia-azedinha
t-abua-picanheira-roxa
avental-couro-ecol%C3%B3gico-preto-baixo-relevo
bon%C3%A9-amante-da-picanha-preto
```

The remaining product slugs must also match the values in
`src/data/mock-products.js`.

## Pagination limitation

The catalog fetches only the URL in `VITE_API_URL`; it never follows `next`.
If the API paginates and a cart item saved in `localStorage` belongs to page 2
or later, that slug is missing from the first-page response. The cart prunes
unknown slugs after a successful response, so that saved item is removed.

This is an accepted scope limit, not a defect to fix here. Keep the catalog on
one page (for example with a larger page size on the endpoint) until
pagination is implemented.

## Deployment

Produce a build for the API with `VITE_USE_MOCKS=false`:

```bash
VITE_USE_MOCKS=false npm run build
```

Vite bakes environment variables at build time and mocks are the default, so
changing `.env` after the build has no effect.

The build assumes the app is served from the root of its origin (`base: '/'`)
and that the API is on the same origin. Under that assumption, `/api/produtos/`
works in production without CORS.

If the app is served under a subpath, such as `/loja/`, set Vite `base` to that
path, point `VITE_API_URL` at the matching API path, rebuild, and check the
generated asset URLs. Images and textures imported by Vite follow `base`; the
explicit API URL does not.

## No `file://` support

The app no longer opens by double-clicking `index.html` or `dist/index.html`.
ES modules, `fetch` and the generated asset URLs require an HTTP server. Use
`npm run dev` locally or serve `web/dist` with `npm run preview`, nginx, or any
static server in production.
