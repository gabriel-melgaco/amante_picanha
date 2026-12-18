# Galeria de fotos para produtos e kits — desenho curto

**Data:** 2026-12-18
**Base:** `3badbbb` (`develop`)

## Objetivo

Permitir múltiplas fotos na galeria principal de produtos e anúncios de kit,
selecionar fotos antes de salvar o cadastro e alterar a foto de um kit mesmo
depois de publicado/agendado/pausado.

## Escopo

- Galeria ordenada de até 8 fotos por produto e por kit; a primeira é a capa
  (`image` atual continua sendo a capa para compatibilidade).
- Variantes continuam com uma única foto própria.
- Administração: adicionar várias fotos, remover da galeria e definir capa.
- Cadastro novo de produto/kit: selecionar fotos antes de salvar; preview
  local e envio automático após a criação, mantendo as pendentes para retry
  se o envio falhar.
- Kit: seção de fotos permanece editável fora de rascunho; demais campos e
  ações de ciclo de vida continuam restritos a rascunho.
- Vitrine: cards continuam usando a capa; página do anúncio mostra galeria
  com imagem principal + miniaturas (para produto, inclui a foto da variante
  quando houver).

## Modelo e API

- `ImageAsset` ganha `position` (inteiro, anulável). Fotos ativas da galeria
  são as de dono `product`/`kit` com `position` não nula, ordenadas por
  `position`; assets antigos/substituídos ou removidos ficam com
  `position=None` (histórico preservado, arquivo não é apagado).
- Migração preenche `position=0` para as capas atuais de produto e kit.
- Endpoints administrativos novos:
  - `POST /api/management/products/<id>/images/` e
    `POST /api/management/listings/kits/<id>/images/`: upload multipart
    (`image`, `operation_id`) adiciona à galeria (máx. 8).
  - `PATCH .../images/<asset_id>/` com `{"cover": true}` define a capa.
  - `DELETE .../images/<asset_id>/` remove a foto ativa da galeria; se era
    capa, promove a próxima ou limpa `image`.
- Endpoints antigos de imagem continuam funcionando: substituem a capa
  atual (comportamento existente), agora também desativando a posição antiga.
- Serializações administrativas e públicas de produto/kit ganham `images`
  (lista ordenada); `image` continua sendo a capa. URLs usam o mesmo
  endpoint de imagem com `?v=<asset_id>`.

## Frontend

- Novo componente reutilizável de galeria para produto e kit: miniaturas,
  seleção múltipla de arquivos, remover, definir capa, enviar pendentes e
  hint de envio ao salvar quando o registro ainda não existe.
- `KitEditor`: usa a galeria; fotos liberadas em qualquer estado do kit;
  upload pendente é disparado após criar o rascunho e antes de publicar.
- `ManagementProducts`: galeria aparece também em "Novo produto"; ao criar
  com fotos pendentes, envia após a criação e mantém o modal aberto para
  retry se algum envio falhar.
- `ListingDetail` e validadores das APIs públicas/administrativas consomem
  `images`; fallback para `[image]` quando ausente em respostas antigas.
- Cards do catálogo não mudam (usam capa).

## Fora de escopo

- Múltiplas fotos por variante.
- Reordenação livre além de escolher a capa.
- Apagar arquivo físico do storage ao remover foto da galeria.
- Alterar outros campos de kit fora de rascunho.

## Testes / aceite

- Backend: migração, upload/append/limite/capa/remoção/idempotência para
  produto e kit, serialização `images`, publicação exigindo capa, imagens
  públicas servidas com `?v` de qualquer foto ativa.
- Frontend: galeria em produto/kit (novo e existente), seleção antes de
  salvar, retry, remover/capa, kit publicado com foto editável, galeria na
  página de detalhe e validação de respostas.
- `pytest` da API, `npm test`, `npm run lint` e `npm run build`.
