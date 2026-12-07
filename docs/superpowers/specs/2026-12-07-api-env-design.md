# Design: Preparação do ambiente da API (Django + DRF + Postgres + MinIO)

Data: 2026-12-07 · Tamanho: mudança pequena-média (scaffolding de ambiente)

## Intenção e por quê

O React hoje roda com mocks (`VITE_USE_MOCKS=true`) e já sabe consumir `/api/produtos/` em formato DRF. Antes de criar apps/endpoints, preparamos o **ambiente**: projeto Django + DRF conectado a **Postgres**, com **MinIO** como storage S3 de imagens/objetos — tudo orquestrado no compose existente e validado no CI. Nenhum app Django é criado nesta fase.

## Metas

- `api/` no monorepo: projeto Django 5 (`config/` settings/urls/wsgi), DRF instalado, sem apps próprios; `/admin/` do Django ativo.
- Compose ganha `db` (postgres:17-alpine com volume + healthcheck), `minio` (com volume + healthcheck) e `minio-init` (one-shot, cria o bucket via `mc`).
- Serviço `api`: build próprio (`api/Dockerfile`), roda `migrate` no boot e expõe dev server em `127.0.0.1:8000`; depende do `db` saudável.
- Storage: `django-storages`/S3 apontando pro MinIO quando as envs S3 existem; fallback pra filesystem local quando não (CI e rodar sem MinIO).
- Tudo dirigido por `.env` (documentado em `deploy/.env.example`): credenciais Postgres, MinIO, bucket, SECRET_KEY, DEBUG.
- CI: job `api` no workflow existente — sobe service-container Postgres, instala reqs, `manage.py check` + `manage.py migrate` — valida o wiring a cada push.

## Não-metas (nesta fase)

- Apps/endpoints (catálogo, produtos, `/api/produtos/`) — fase seguinte.
- Servir o site pelo Django; nginx proxy `/api` — vem com o primeiro endpoint real.
- Deploy do stack da API no melgaserver — nada para servir ainda; sobe quando houver app.
- Superuser automático — one-liner documentado, criado sob demanda.

## Decisões do builder (vetoáveis)

- Imagens: `python:3.12-slim`, `postgres:17-alpine`; MinIO virou `pgsty/silo` (fork mantido) — a MinIO removeu `minio/minio`/`minio/mc` do Docker Hub (set/2026) e o quay.io passou a exigir auth; silo usa as mesmas envs `MINIO_ROOT_*`, mesma API S3 e inclui o `mc`.
- Sem `python-dotenv`: envs chegam pelo `env_file` do compose; CI injeta direto.
- Fallback filesystem no storage para não travar dev/CI sem MinIO.
- CI sem MinIO (storage só é exercitado quando houver mídia de verdade).
