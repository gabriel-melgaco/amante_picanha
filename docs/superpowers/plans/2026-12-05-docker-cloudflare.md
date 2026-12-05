# Docker + Cloudflare Tunnel Environment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a production static Docker image of the React app, a safe Compose setup bound to localhost, and deployment docs for a named or quick Cloudflare Tunnel.

**Architecture:** A root-context multi-stage Dockerfile builds `web/` with Node 24 and serves `web/dist` from Nginx. Compose runs the `web` container on `127.0.0.1:8080`; an optional `cloudflared` service under the `tunnel` profile publishes it using a token from an untracked `.env`. The repo-only change does not deploy, create DNS or start any public tunnel.

**Tech Stack:** Docker 28, Docker Compose 2.34, Node 24 Alpine, Nginx stable Alpine, Vite 8, Cloudflare Tunnel (`cloudflare/cloudflared`).

**Spec:** `docs/superpowers/specs/2026-12-05-docker-cloudflare-design.md`

## Global Constraints

- No changes to `web/src`, `web/index.html`, `web/vite.config.js`, the root `assets/`, or `FERRO — Chef’s Knife No. 7.html`.
- The Docker build context is the repository root because Vite imports the root `assets/` from `web/src`.
- The default host bind is `127.0.0.1:8080`; no public host port in the default setup.
- Mocks remain the default (`VITE_USE_MOCKS=true`). The public preview shows demo product data; there is no DRF service or `/api` proxy in this change.
- No real `TUNNEL_TOKEN` is written to the repo; the root `.env` is gitignored and the example token is empty.
- No server deployment, Cloudflare tunnel creation, DNS change, push or public exposure is performed by this plan.
- Node 24, `nginx:stable-alpine`, Docker Compose v2. The server already has Docker 28 and Compose 2.34.
- Commit after each task; do not push or merge.
- Shell commands run from the repository root unless the step says otherwise.
- The documented server path is `/home/amante_picanha` with a one-time `sudo mkdir/chown`, or `~/amante_picanha` when sudo is unavailable.

## Review Focus

- Building from `web/` instead of the repository root makes the Vite build fail or omit the root `assets/`. Task 1 checks the image files and serves a hashed image.
- A bind of `0.0.0.0:8080` exposes the app without the tunnel. Task 2 checks `docker compose config` keeps `127.0.0.1`.
- A real tunnel token can leak through `.env`, a Docker build arg or an image layer. Task 2/3 check git status, the example file and image env; the token is runtime-only.
- Setting `VITE_USE_MOCKS=false` without a reachable API makes the catalog fail; the docs must keep mocks as the default and explain the absolute-URL/proxy requirement. Task 3 checks the docs.
- Stale `index.html` or an unhealthy container makes an apparently running deploy serve old JS or fail behind the tunnel. Task 1 checks cache headers; Task 2 checks health and curl.

---

### Task 1: Production image and Nginx

**Files:**
- Create: `Dockerfile`, `.dockerignore`, `deploy/nginx.conf`
- Modify: `.gitignore` (add `/.env`)

**Interfaces:**
- Produces an image runnable as `docker run -p 127.0.0.1:18080:80 <image>`.
- Produces Nginx on container port 80 with `index.html` no-cache, hashed `/assets/*` cached one year, SPA fallback and a `/` health endpoint.
- Produces the image name `amante-picanha-web:local` for Task 2, and a Dockerfile healthcheck used by Compose.

- [ ] **Step 1: Add the root env ignore**

Append `/.env` to `.gitignore` next to the existing entries. Do not ignore `deploy/.env.example`.

- [ ] **Step 2: Write `Dockerfile`**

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

- [ ] **Step 3: Write `deploy/nginx.conf`**

```nginx
server {
    listen 80;
    server_name _;
    root /usr/share/nginx/html;
    index index.html;
    server_tokens off;

    add_header X-Content-Type-Options nosniff always;
    add_header Referrer-Policy strict-origin-when-cross-origin always;
    add_header X-Frame-Options SAMEORIGIN always;

    location /assets/ {
        try_files $uri =404;
        expires 1y;
    }

    location = /index.html {
        expires -1;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }

    gzip on;
    gzip_comp_level 5;
    gzip_min_length 1024;
    gzip_types text/css text/javascript application/javascript application/json image/svg+xml;
}
```

- [ ] **Step 4: Write `.dockerignore`**

```
.git
.gitignore
.worktrees
.superpowers
backups
docs
tools
web/node_modules
web/dist
web/.env
web/.env.*
!web/.env.example
.env
.env.*
!deploy/.env.example
Gemini_Generated_Image_*.jpeg
knife-model.jpg
```

- [ ] **Step 5: Build the image**

Run:

```bash
docker build -t amante-picanha-web:test .
```

Expected: exit 0. If `npm ci` fails on Alpine’s native Rollup package, change the build stage to `node:24-bookworm-slim` and repeat; do not change the app source.

- [ ] **Step 6: Run the image and verify the page**

```bash
docker run -d --rm --name amante-web-test -p 127.0.0.1:18080:80 amante-picanha-web:test
sleep 2
curl -fsSI http://127.0.0.1:18080/ | head -1
curl -fsS http://127.0.0.1:18080/ | grep -F '<title>Facas | Amante da Picanha</title>'
asset=$(curl -fsS http://127.0.0.1:18080/ | grep -oE '/assets/[^"]+\.js' | head -1)
curl -fsSI "http://127.0.0.1:18080$asset" | head -1
docker exec amante-web-test ls /usr/share/nginx/html/assets | grep -E 'heineken|logo|finish'
```

Expected: `HTTP/1.1 200 OK` for both the page and the JS asset, the title matches, and the image contains the product/logo/finish hashed files (root `assets/` reached the build).

Check cache headers:

```bash
curl -fsSI http://127.0.0.1:18080/ | grep -i '^cache-control'
curl -fsSI "http://127.0.0.1:18080$asset" | grep -i '^cache-control'
```

Expected: `no-cache` for the document and a long `max-age` for the hashed JS.

- [ ] **Step 7: Check a browser render and stop the test container**

```bash
google-chrome --headless=new --enable-unsafe-swiftshader --hide-scrollbars \
  --window-size=1280,800 --virtual-time-budget=8000 \
  --screenshot=/tmp/opencode/docker-page.png http://127.0.0.1:18080/
docker stop amante-web-test
```

Expected: a screenshot exists and shows the knives page; the container stops cleanly.

- [ ] **Step 8: Commit**

```bash
git add Dockerfile .dockerignore deploy/nginx.conf .gitignore
git commit -m "feat: add production Docker image"
```

---

### Task 2: Compose and environment example

**Files:**
- Create: `compose.yaml`, `deploy/.env.example`

**Interfaces:**
- Consumes the Task 1 image build and port 80.
- Produces `web` on `${WEB_BIND:-127.0.0.1:8080}:80`, and an optional `cloudflared` service under profile `tunnel` using `TUNNEL_TOKEN`.
- Produces the env names `VITE_USE_MOCKS`, `VITE_API_URL`, `WEB_BIND`, `TUNNEL_TOKEN` for Task 3.

- [ ] **Step 1: Write `deploy/.env.example`**

```
# Demo data from mocks. Set false only when an API is reachable.
VITE_USE_MOCKS=true
VITE_API_URL=/api/produtos/

# Keep the app on localhost; publish only through the tunnel.
WEB_BIND=127.0.0.1:8080

# Named Cloudflare Tunnel token. Leave blank for web-only/quick-tunnel use.
TUNNEL_TOKEN=
```

- [ ] **Step 2: Write `compose.yaml`**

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

- [ ] **Step 3: Validate Compose and the default bind**

```bash
docker compose --env-file deploy/.env.example config >/tmp/opencode/compose-config.yml
grep -F 'host_ip: 127.0.0.1' /tmp/opencode/compose-config.yml
grep -F 'published: "8080"' /tmp/opencode/compose-config.yml
docker compose --profile tunnel --env-file deploy/.env.example config | grep -F 'cloudflared:'
```

Expected: config exits 0, the published host is `host_ip: 127.0.0.1` with `published: "8080"`, and the `cloudflared` service appears only when `--profile tunnel` is selected.

- [ ] **Step 4: Run the Compose stack on a test port**

```bash
WEB_BIND=127.0.0.1:18081 docker compose --env-file deploy/.env.example up -d --build --wait web
curl -fsSI http://127.0.0.1:18081/ | head -1
docker inspect --format '{{.State.Health.Status}}' "$(docker compose --env-file deploy/.env.example ps -q web)"
docker compose --env-file deploy/.env.example ps
```

Expected: 200 from the page, health status `healthy` (the `--wait` waits through the 30 s interval), and no `cloudflared` service because no profile was selected.

- [ ] **Step 5: Confirm no token is committed or baked in**

```bash
git grep -n 'TUNNEL_TOKEN' -- ':!docs' ':!web/node_modules' || true
test ! -f .env && echo 'no root .env'
docker image inspect amante-picanha-web:local --format '{{json .Config.Env}}' | grep -i tunnel || echo 'no tunnel env in image'
```

Expected: only the blank example/docs references remain; no `.env`; no tunnel token in image env.

- [ ] **Step 6: Stop the stack and commit**

```bash
docker compose --env-file deploy/.env.example down
git add compose.yaml deploy/.env.example
git commit -m "feat: add Docker Compose and tunnel profile"
```

---

### Task 3: Deployment and tunnel documentation

**Files:**
- Create: `deploy/README.md`
- Modify: `README.md`

**Interfaces:**
- Consumes `compose.yaml`, `deploy/.env.example`, the image and the `tunnel` profile from Tasks 1–2.
- Produces the operator runbook for `/home/amante_picanha`, named tunnel and quick tunnel.

- [ ] **Step 1: Write `deploy/README.md`**

Cover, with exact commands:

1. **What runs:** Nginx static image, default `127.0.0.1:8080`, mock data, no auth/checkout.
2. **Prerequisites:** Docker + Compose on `melgaserver`; SSH access; Cloudflare account/domain only for a named tunnel.
3. **Server path:** `sudo mkdir -p /home/amante_picanha && sudo chown "$USER:$USER" /home/amante_picanha`; alternative `~/amante_picanha`.
4. **Get the code:** the Docker files are on `docker-cloudflare` until merged. Use that branch, or merge into `develop` first. Then `git push origin <branch>` and clone with `--branch <branch>`, or run this from the directory that contains `Dockerfile`/`compose.yaml`:
   ```bash
   rsync -az --exclude .git --exclude .worktrees --exclude .superpowers --exclude node_modules --exclude web/dist --exclude .env --exclude 'web/.env*' \
     ./ melgaserver:/home/amante_picanha/
   ```
   Note that the files are not on `develop` until the feature branch is merged.
5. **Environment:** `cp deploy/.env.example .env`, `chmod 600 .env`, edit the values. Keep `VITE_USE_MOCKS=true` until the API exists.
6. **Build and run:** `docker compose up -d --build --wait web`, `docker compose ps`, `curl -I http://127.0.0.1:8080`. Expected: `web` healthy after the 30 s healthcheck interval.
7. **Named tunnel:** create the tunnel in Cloudflare Zero Trust, add a public hostname whose service is `http://web:80`, copy the token into `TUNNEL_TOKEN`, run `docker compose --profile tunnel up -d --build`, and check `docker compose logs -f cloudflared`. Cloudflare creates the DNS record.
8. **Quick tunnel:** keep `web` up and run
   ```bash
   docker run --rm --network host cloudflare/cloudflared:latest tunnel --url http://127.0.0.1:8080
   ```
   Copy the printed `https://*.trycloudflare.com` URL. This is temporary, has no SLA and changes on every run.
9. **Updates and health:** `git pull --ff-only` (or rsync) then `docker compose up -d --build`; `docker compose logs -f web`; `docker inspect --format '{{.State.Health.Status}}' "$(docker compose ps -q web)"`.
10. **Limits and security:** `.env` is secret and chmod 600; no public host port; the tunnel is the only ingress; the page shows mock prices; no `/api` proxy. When DRF exists, set `VITE_API_URL` to an absolute URL with CORS or add a proxy in a separate change.
11. **Troubleshooting:** build cannot find `assets/` → use the repository root as context; tunnel 502 → service URL `http://web:80` and a healthy `web`; catalog error after setting mocks false → no reachable API.

- [ ] **Step 2: Add a short deploy section to `README.md`**

Keep it three lines: Docker + Cloudflare Tunnel, the default command, and the link to `deploy/README.md`. Do not duplicate the runbook.

- [ ] **Step 3: Run the final repo-local checks**

```bash
cd web && npm test && npm run build
cd ..
docker compose --env-file deploy/.env.example config >/dev/null
docker build -t amante-picanha-web:test .
```

Expected: 15/15 tests, successful build, valid Compose config and Docker image.

- [ ] **Step 4: Verify the documented default path once more**

```bash
WEB_BIND=127.0.0.1:18082 docker compose --env-file deploy/.env.example up -d --build --wait web
curl -fsSI http://127.0.0.1:18082/ | head -1
docker inspect --format '{{.State.Health.Status}}' "$(docker compose --env-file deploy/.env.example ps -q web)"
docker compose --env-file deploy/.env.example down
```

Expected: 200, `healthy`; no `cloudflared` started; no `.env` created by the test.

- [ ] **Step 5: Check the final tree and commit**

```bash
git status --short
git grep -n 'TUNNEL_TOKEN=.' -- ':!deploy/.env.example' ':!deploy/README.md' ':!docs' ':!web/node_modules' || true
git add README.md deploy/README.md
git commit -m "docs: add Docker and Cloudflare Tunnel runbook"
```

Expected: only `README.md` and `deploy/README.md` are staged; the token grep returns no real token.

---

## Self-Review

- **Spec coverage:** multi-stage image, Nginx, compose, localhost bind, optional named tunnel, quick tunnel docs, env example, path alternatives, secrets, API/mock limitation and local verification all map to Tasks 1–3.
- **Step scan:** every step has a command and expected result; no TBD. The only conditional is the Alpine native-build fallback, with a concrete alternative.
- **Type consistency:** image `amante-picanha-web:local`, port 80, `web` service, `TUNNEL_TOKEN`, `WEB_BIND`, `VITE_USE_MOCKS` and `VITE_API_URL` have the same names in every task.
- **Review Focus:** root context/assets (Task 1), public bind (Task 2), secret leakage (Tasks 2–3), mocks/no API (Task 3), cache/health (Tasks 1–2).
- **Proportion:** the plan is configuration-scale, not a transcript; the Dockerfile, Nginx and Compose bodies are the deliverable contracts and are fixed where the spec pins them.
