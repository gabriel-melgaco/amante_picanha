# Galeria de fotos para produtos e kits — plano

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Adicionar galeria ordenada de até 8 fotos para produtos e kits, permitir escolher fotos de kit antes de salvar e liberar troca de foto do kit em qualquer estado.

**Architecture:** `ImageAsset.position` define a galeria ativa (ordem 0..n-1); `Product.image`/`Listing.image` continua sendo a capa. Os endpoints antigos de upload passam a inserir a nova foto como capa mantendo a anterior na galeria; endpoints novos adicionam foto ao fim, definem capa e removem da galeria sem apagar o asset/arquivo. Serializações expõem `images`; UI usa um bloco de galeria em produto e kit, e a página de anúncio mostra miniaturas.

**Tech Stack:** Django 5.2, PostgreSQL, Pillow, React 19, Vite, Vitest, Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-18-gallery-images-design.md`

## Global Constraints

- Máximo de 8 fotos ativas por produto/kit; variantes continuam com uma foto própria.
- Remover/substituir não apaga o arquivo nem o `ImageAsset` histórico; apenas tira `position`.
- `image` continua sendo a capa (primeira foto) em todas as respostas.
- Fallback `[image]` no frontend quando `images` faltar em fixtures/respostas antigas.
- Kit: foto editável em qualquer estado; demais campos/ações de edição continuam restritos a rascunho.

## Tasks

### Task 1: Modelo, migração e serialização da galeria

**Files:** `api/products/models.py`, `api/products/migrations/0004_imageasset_position.py`, `api/products/http.py`, `api/listings/http.py`, `api/products/selectors.py`, `api/listings/selectors.py`

- [ ] Adicionar `position = models.PositiveIntegerField(null=True, blank=True)` em `ImageAsset`.
- [ ] Migração: adicionar campo e preencher `position=0` para assets referenciados por `Product.image`, `Variant.image` (não usado na galeria) e `Listing.image` de kits? Preencher somente product/kit covers; variante permanece `None`.
- [ ] Helper `active_gallery(owner)` ordenando `position` não nulo; serializar `images` em produto (admin/público) e kit (admin/público).
- [ ] Testes backend de serialização/migração.

### Task 2: Endpoints de galeria e upload como nova capa

**Files:** `api/products/views.py`, `api/products/management_urls.py`, `api/listings/views.py`, `api/listings/management_urls.py`, testes `test_images.py`, `test_kit_images.py`, `test_public_images.py`

- [ ] Upload antigo de produto/kit: nova imagem vira capa (`image`), `position=0`; posições ativas existentes +1; antiga capa permanece na galeria; rejeitar acima de 8 com 400 `fields.image`.
- [ ] POST `/products/<id>/images/` e `/listings/kits/<id>/images/` (multipart `image`, `operation_id`): adiciona ao fim; se não há capa, define capa; limite 8; idempotência por `operation_id`.
- [ ] PATCH `.../images/<asset_id>/` `{"cover": true}`: reordena capa para posição 0 e atualiza `image`.
- [ ] DELETE `.../images/<asset_id>/`: remove da galeria (`position=None`), promove próxima se era capa ou limpa `image`.
- [ ] `PublicListingProductImageView` resolve `?v=<asset_id>` para asset ativo da galeria (produto/kit) e mantém fallback capa; `PublicListingVariantImageView` mantém variante.
- [ ] Testes de API para append/cover/delete/limite/idempotência/serving público.

### Task 3: APIs do frontend

**Files:** `web/src/api/managementProducts.js`, `web/src/api/managementKits.js`, `web/src/api/products.js`, `web/src/api/listings.js`, testes `managementProducts.test.js`, `managementKits.test.js`, `products.test.js`, `listings.test.js`

- [ ] Endpoints/funções `addProductImage`, `removeProductImage`, `setProductImageCover` e equivalentes kit (`addKitImage`, `removeKitImage`, `setKitImageCover`).
- [ ] Validadores aceitam/expõem `images` (array de imagens válidas); respostas sem `images` continuam aceitas com fallback.
- [ ] Testes das novas chamadas e validação.

### Task 4: Galeria no editor de kit

**Files:** `web/src/components/KitEditor.jsx`, `web/src/pages/KitManagement.jsx` (se necessário), `web/src/pages/KitManagement.test.jsx`, `web/src/styles.css`

- [ ] Seção de fotos: miniaturas de todas as fotos (`kit.images` + `image` fallback), ações `Definir capa` e `Remover foto`; upload de novas fotos mantém `Enviar foto`/`Tentar enviar mesma foto` e usa `uploadKitImage` (nova capa/append).
- [ ] Habilitar seleção/upload de foto quando `kit` existe em qualquer estado; para kit novo, permitir selecionar arquivo(s) e enviar automaticamente após salvar rascunho (inclusive antes de publicar).
- [ ] Atualizar testes: foto editável em kit publicado, múltiplas fotos, capa/remoção, pré-save.

### Task 5: Galeria no cadastro de produtos

**Files:** `web/src/pages/ManagementProducts.jsx`, `web/src/components/ImageGalleryField.jsx` (novo), `web/src/pages/ManagementProducts.test.jsx`, `web/src/styles.css`

- [ ] Criar componente de galeria reutilizável para listar extras (exclui capa), com input múltiplo, remover e definir capa.
- [ ] Em produto existente, manter `ProductImageField` como capa (compatibilidade) e renderizar galeria de fotos extras; após upload/remoção/capa, refazer `selected`/lista.
- [ ] Em novo produto, permitir selecionar fotos locais (preview mínimo) e enviá-las após criar, mantendo modal aberto para retry se falhar.
- [ ] Testes de múltiplas fotos, capa/remoção e pré-save.

### Task 6: Galeria na página do anúncio

**Files:** `web/src/pages/ListingDetail.jsx`, `web/src/pages/ListingDetail.test.jsx`, `web/src/styles.css`

- [ ] Montar lista de mídia: kit = `listing.images ?? [image]`; produto = dedupe `[variant?.image, ...listing.images]` com fallback.
- [ ] Renderizar miniaturas clicáveis quando houver mais de uma foto, mantendo loader/erro atuais.
- [ ] Testes de galeria no detalhe (kit e produto).

### Task 7: Verificação

- [ ] Rodar testes backend (`python manage.py test`), `npm test`, `npm run lint`, `npm run build`, `git diff --check`.
- [ ] Commit e push em `develop` só depois de tudo verde.
