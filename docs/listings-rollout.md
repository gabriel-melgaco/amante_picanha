# Ativação da vitrine de anúncios (procedimento do operador)

O código padrão compila a vitrine **real** (`VITE_USE_MOCKS=false`,
`VITE_API_URL=/api/listings/`). O modo demonstração com os 13 mocks só é
ativado por opt-in explícito (`VITE_USE_MOCKS=true`).

## Condição atual conhecida

- `Dockerfile`, `compose.yaml`, `web/.env.example` e `deploy/.env.example`
  têm o padrão real.
- O arquivo de ambiente **ativo do servidor**, lido por `deploy/release.py`
  (`ENV_FILE` ou `$OPS_DIR/.env`, por padrão `~/amante_picanha/.env`),
  ainda contém `VITE_USE_MOCKS=true` e `VITE_API_URL=/api/produtos/`.
  O `release.py` passa esse arquivo ao `docker compose`, então os valores
  ativos sobrescrevem o padrão do `Dockerfile`/`compose.yaml` e o build
  resultante continua em modo demonstração.
- Este repositório **não altera** o `.env` ativo nem publica a mudança.
  Enquanto o `.env` ativo não for ajustado e uma publicação for aprovada,
  a vitrine em produção continua mostrando os mocks; isso é bloqueio de
  rollout, não bug do build padrão.

## Pré-voo (somente após aprovação separada)

1. Fazer backup do arquivo de ambiente ativo (sem imprimir segredos).
2. No `.env` ativo, ajustar apenas as chaves do frontend:
   - `VITE_USE_MOCKS=false`
   - `VITE_API_URL=/api/listings/`
3. Confirmar sem expor segredos:
   `grep -E '^VITE_(USE_MOCKS|API_URL)=' <env-file>`
4. Build/verificação isolados antes de publicar (sem banco ativo):
   - Build real sem override:
     `npm --prefix web run build`
     O bundle `web/dist/assets/index-*.js` deve conter `/api/listings/`,
     **não** conter o chunk `mock-products-*.js` nem o literal
     `Heineken com abridor`.
   - Build demo explícito (teste separado, nunca o de produção):
     `VITE_USE_MOCKS=true npm --prefix web run build`
     Deve conter `mock-products-*.js` e o literal dos mocks.
5. Publicação autorizada pelo procedimento normal de release (fora do
   escopo destas correções; não executar deploy/restart sem aprovação).

## Verificação após publicar

- Rede do navegador: `GET /api/listings/?page=1&page_size=20` e
  `GET /api/categories/` com 200; nenhum `/api/produtos/`.
- Home/catálogo: cards de anúncios com dados reais; sem “+ carrinho” nos
  anúncios; modo esgotado visível sem compra.
- Detalhe histórico (`/produto/<slug>`): anúncio encerrado/indisponível sem
  preço, opções, mídia atual ou botão de compra; slug nunca publicado 404.
- Carrinho antigo (se houver slugs no `localStorage`): itens legados aparecem
  bloqueados e “Continuar compra” fica desabilitado, sem poda automática.

## Exposição histórica e revisão de legado

A migração `listings.0004` faz backfill de `exposed_at` apenas quando existe
prova demonstrável no legado: campanha publicada imediatamente
(`published_at >= starts_at` e janela aberta nesse instante), que o serviço
validava e tornava pública na mesma transação. Campanhas agendadas, pausadas
ou encerradas antes do início, ou sem exposição observada dentro da janela,
permanecem com `exposed_at=NULL` e URL histórica fechada (404); nenhuma data
é adivinhada.

Para revisão operacional (somente leitura, sem alterar dados):

```bash
python manage.py revisar_exposicao_anuncios
python manage.py revisar_exposicao_anuncios --json
```

O relatório lista os anúncios não-rascunho com `exposed_at` nulo. Só reabra
um histórico após evidência externa demonstrável (por exemplo, registro de
visita/publicação comprovado); o comando não altera o banco.

## Rollback

Restaurar no `.env` ativo os valores anteriores (`VITE_USE_MOCKS=true`,
`VITE_API_URL=/api/produtos/`) e repetir o procedimento de publicação
autorizado. O modo demonstração é intencionalmente explícito.
