# Docker + Cloudflare Tunnel environment for the React app

Date: 2026-12-05
Status: approved
Approach: Docker Compose with Nginx and an optional containerized `cloudflared`

## Why

The React app currently runs through Vite (`npm run dev`) or a local static
server. The user wants a repeatable way to run it in Docker on `melgaserver`
and expose it through a Cloudflare Tunnel, without publishing a host port
directly to the internet. This change prepares the repo; the user will copy
and operate it on the server.

## What exists

- The app is in `web/`, built with Vite and served as static files.
- Product data still comes from mocks; there is no DRF service in this repo.
- `web/` imports images from the repository-root `assets/`, so the Docker
  build context must be the repository root.
- Server `melgaserver` (SSH works): Docker 28 and Compose 2.34 are installed;
  `cloudflared` is not installed; `/home/amante_picanha` does not exist and
  `sudo` requires a password.
- Local `develop` is ahead of `origin/develop`; the React work has not been
  pushed.
- There are no Dockerfiles, compose files or tunnel configs yet.

## Goals

1. Build a production static image from `web/` with a multi-stage Node build
   and Nginx.
2. Run it with Compose on the server, bound to `127.0.0.1:8080` by default so
   no host port is publicly exposed.
3. Provide an optional `cloudflared` Compose profile for a named tunnel whose
   token comes from an untracked `.env`.
4. Document a quick-tunnel demo path that needs no Cloudflare account or token.
5. Document the deployment steps for `/home/amante_picanha` (or
   `~/amante_picanha` when sudo is unavailable).
6. Keep the local Vite workflow unchanged.

## Non-goals

- Deploying to the server, creating a Cloudflare tunnel, DNS records or
  tokens from this session.
- A Django/DRF service, API proxy, authentication, checkout or admin.
- TLS certificates on the host; Cloudflare terminates TLS.
- CI, image registry, Kubernetes or a reverse proxy beyond Nginx.
- A production-grade multi-page routing setup; the page uses hash anchors.

## Anti-goals

- Committing `TUNNEL_TOKEN` or any secret.
- Publishing port 80/443 on the host by default.
- Serving the Vite dev server in production.
- Breaking `npm run dev`, `npm test` or `npm run build` in `web/`.
- Hiding the fact that the public page shows mock/demo product data.

## Approaches considered

1. **Compose with Nginx and optional cloudflared (chosen).** One compose
   file, one image, a safe localhost bind, and a tunnel profile. No host
   `cloudflared` install; the same repo documents both named and quick
   tunnels.
2. **Docker image only, host-managed cloudflared.** Requires installing and
   maintaining `cloudflared` as a systemd service on the server; the tunnel
   is independent of the app. More host setup and sudo, less self-contained.
3. **Cloudflare Pages.** No Docker or `melgaserver`; rejected because it does
   not match the requested environment.

The user chose 1.

## Design

### Files

| Path | Purpose |
|---|---|
| `Dockerfile` | multi-stage Node 24 → Nginx static image |
| `.dockerignore` | keep node_modules, dist, git and workspace scratch out of the context |
| `compose.yaml` | `web` service plus optional `cloudflared` tunnel service |
| `deploy/nginx.conf` | SPA fallback, cache headers for hashed assets, no-cache index |
| `deploy/.env.example` | `VITE_USE_MOCKS`, `VITE_API_URL`, `WEB_BIND`, `TUNNEL_TOKEN` |
| `deploy/README.md` | server copy, build, run, named tunnel and quick tunnel |
| `README.md` | short deploy section pointing to `deploy/README.md` |
| `.gitignore` | add `/.env`; keep secrets out |

No app source changes. The original HTML and existing assets stay as they are.

### Image

```dockerfile
FROM node:24-alpine AS build
WORKDIR /app
COPY web/package.json web/package-lock.json ./web/
RUN cd web && npm ci
COPY web ./web
COPY assets ./assets
ARG VITE_USE_MOCKS=true
ARG VITE_API_URL=/api/produtos/
ENV VITE_USE_MOCKS=$VITE_USE_MOCKS
ENV VITE_API_URL=$VITE_API_URL
RUN cd web && npm run build

FROM nginx:stable-alpine
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/web/dist /usr/share/nginx/html
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1/ || exit 1
```

The Vite build args are baked at build time. The default is mocks; the image
contains no API secrets and no Node runtime.

### Nginx

- `root /usr/share/nginx/html`, `try_files $uri $uri/ /index.html`.
- Hashed `/assets/*` get long-lived immutable caching.
- `index.html` is `no-cache` so a new deploy is picked up.
- `server_tokens off` and basic security headers; no CSP because Three.js and
  fonts come from CDNs.
- No `/api` proxy. With mocks this is irrelevant. When DRF exists, either use
  an absolute `VITE_API_URL` with CORS or add a proxy as a separate change.

### Compose

```yaml
services:
  web:
    build:
      context: .
      args:
        VITE_USE_MOCKS: ${VITE_USE_MOCKS:-true}
        VITE_API_URL: ${VITE_API_URL:-/api/produtos/}
    image: amante-picanha-web:local
    restart: unless-stopped
    ports:
      - "${WEB_BIND:-127.0.0.1:8080}:80"
    healthcheck:
      test: ["CMD", "wget", "-qO-", "http://127.0.0.1/"]
      interval: 30s
      timeout: 5s
      retries: 3

  cloudflared:
    image: cloudflare/cloudflared:latest
    restart: unless-stopped
    command: tunnel --no-autoupdate run
    environment:
      TUNNEL_TOKEN: ${TUNNEL_TOKEN:-}
    depends_on:
      web:
        condition: service_healthy
    profiles: ["tunnel"]
```

- Default: `docker compose up -d --build web` → `http://127.0.0.1:8080`.
- Named tunnel: set `TUNNEL_TOKEN` in `.env`, configure the public hostname in
  the Cloudflare dashboard to `http://web:80`, then
  `docker compose --profile tunnel up -d --build`.
- Quick demo tunnel: `docker run --rm --network host
  cloudflare/cloudflared:latest tunnel --url http://127.0.0.1:8080`; the URL
  is printed in the logs. This is temporary and not for production.
- `WEB_BIND` can be widened for LAN testing; the public path should stay the
  tunnel.

### Deployment path

The server currently has no `/home/amante_picanha`. `deploy/README.md` will
show:

```bash
sudo mkdir -p /home/amante_picanha
sudo chown "$USER:$USER" /home/amante_picanha
```

and use that path in the commands. If sudo is not available, use
`~/amante_picanha` instead. The docs also state that `develop` is currently
local-only: push it first, or copy the working tree with `rsync` excluding
`node_modules`, `.git`, `.worktrees` and `dist`.

### Secrets and exposure

- `TUNNEL_TOKEN` lives only in the server-side `.env`, which is gitignored and
  should be `chmod 600`.
- The default bind is `127.0.0.1`; no firewall change is required.
- The tunnel is the only public ingress; Cloudflare handles TLS and DNS.
- The page has no authentication and uses mock prices; this is a demo/public
  preview until the DRF and real checkout exist.

### Verification

Repo/local only (no server deploy, no public tunnel during implementation):

1. `npm test` and `npm run build` in `web/` still pass.
2. `docker build -t amante-picanha-web:test .` succeeds.
3. `docker run --rm -p 127.0.0.1:8080:80 amante-picanha-web:test` serves the
   page; `curl -I` returns 200 and the HTML title/catalog assets load.
4. `docker compose config` is valid with `deploy/.env.example`; the
   `cloudflared` profile is optional and does not start by default.
5. `docker compose up -d --build web` starts the container and the healthcheck
   becomes healthy; `docker compose down` cleans up.
6. The original page and local Vite workflow are unchanged.

Named/quick tunnel and server deployment are documented but not executed in
this change.

## Decisions made

- Compose approach, chosen by the user.
- Root Docker build context because Vite imports root `assets/`.
- Nginx static serving; no Vite dev server in production.
- Mocks remain the default; the public preview is demo data.
- No `/api` proxy in Nginx now; DRF integration is a separate change.
- Containerized `cloudflared` under a profile; quick tunnel documented as a
  one-off Docker command.
- Safe `127.0.0.1:8080` bind; secrets only in `.env`.
- `/home/amante_picanha` documented with sudo creation, `~/amante_picanha` as
  the no-sudo alternative.

## Left to the builder

- Exact Nginx header/cache set and healthcheck wording.
- Whether to pin image tags more tightly than `node:24-alpine`,
  `nginx:stable-alpine` and `cloudflare/cloudflared:latest`.
- Exact `.dockerignore` entries.
- README section wording and the copy/rsync command details.
- Whether to add a `Makefile`; not planned.
