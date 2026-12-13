# Categorias hierárquicas e área administrativa — plano

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** entregar o app `categories`, a API pública/administrativa, o seed
legado, a gestão React de categorias e o atalho administrativo no painel.

**Tech Stack:** Django 5.2 + PostgreSQL 17, React 19 + Vite + Vitest.

**Spec:** `docs/superpowers/specs/2026-12-13-categories-admin-design.md`

## Global Constraints

- Código e comentários em inglês; interface e documentação em português.
- Sem deploy/restart, `.env`, migrations no banco ativo, commit intermediário,
  reset/clean, exclusão de dados/containers/volumes.
- Migrations somente em PostgreSQL isolado.
- Não implementar produtos, anúncios, estoque, preços, pagamento, imagens.
- Não trocar `can_access_admin` por `is_staff`/`is_superuser`.
- Nenhum `DELETE` de categoria.
- Preservar carrinho e contratos existentes de accounts/clients.

## Tasks

### 1. Modelo, leitura da árvore e seed

- Criar `api/categories/{__init__,apps,models,selectors}.py`.
- Criar migrations `0001_initial` e `0002_seed_legacy_categories`.
- Testes: modelo/constraints, seed novo/repetido/preservando edição,
  disponibilidade efetiva, ordenação, caminho e ausência de N+1.
- Verificação: `manage.py check`, `makemigrations --check --dry-run`,
  testes `categories.tests.test_models` e `test_migrations`.

### 2. Serviço de escrita e concorrência

- Criar `api/categories/services.py` com normalização de slug, validação de
  tipos/limites/pai/ciclo, advisory lock e escrita atômica.
- Testes: criação, edição, slug explícito/derivado, colisão, pai inexistente,
  auto-parentesco, ciclo indireto, concorrência A→B/B→A sem deadlock.
- Verificação: testes de serviço e concorrência em PostgreSQL isolado.

### 3. API administrativa e pública

- Criar `http.py`, `views.py`, `urls.py`, `management_urls.py`.
- Configurar `INSTALLED_APPS`, `config/urls.py`, limite de corpo e erro CSRF
  JSON para `/api/management/categories`.
- Testes: CRUD sem DELETE, 401/403 (comum, staff/superuser sem grupo, conta
  inativa/não verificada/revogação), CSRF, 405, allowlist/tipos, privacidade,
  filtros/busca, projeção pública sem subárvore inativa e N+1.
- Verificação: testes de API e regressões accounts/clients.

### 4. Migração de dados e README/contrato

- Confirmar seed em banco novo e banco já com accounts/clients, preservando
  usuários, sessões e dados.
- Documentar contrato final e limites no design doc.

### 5. API client e integração do catálogo

- Criar `web/src/api/categories.js` e `web/src/hooks/useCategories.js`.
- Reescrever `data/categories.js` e `lib/search.js` para receber categorias
  públicas; atualizar `App`, `Nav`, `Catalog`, `HomePage`.
- Testes: validação de resposta, erros, ordem/nomes da API, descarte de slug
  desconhecido/inativo, raiz vazia, caminho de subcategoria, busca, API
  indisponível com retry sem perder carrinho.
- Verificação: testes focados, suíte web, lint e build.

### 6. Tela administrativa e atalho no painel

- Adicionar rota/nav em `Management` e criar `ManagementCategories`.
- Adicionar item “Área administrativa” em `AccountPanel`.
- Testes: gate em acesso direto, árvore/estados, seletor de pai sem self e
  descendentes, confirmação de inativação, erro preservando rascunho,
  resultado incerto, resposta obsoleta, capability true/false, logout/troca.
- Verificação: suíte web completa, lint e build.

### 7. Gate final

- Rodar backend: `check`, `makemigrations --check --dry-run`, testes
  `categories` + regressões accounts/clients.
- Rodar web: `npm test -- --maxWorkers=1`, `npm run lint`, `npm run build`.
- Registrar warnings/exits reais.
- Commit e push em `develop` somente ao final.
