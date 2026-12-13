# Produtos: CRUD administrativo, variantes e estoque — desenho

**Data:** 2026-12-13
**Base:** `d0e3534dfd0478d51966a582186c9551a3106d7a` (`develop`)

## Objetivo

Criar o app Django `products` e a seção `/management/products` para cadastrar
produtos, variantes com SKU próprio, saldo individual e movimentos auditados.
Nada disso publica produto, define preço ou cria rota pública de catálogo.

## Fora de escopo

Anúncios, preço, catálogo público dinâmico, carrinho no servidor, checkout,
reserva/baixa por venda, importação dos 13 mocks, ERP e `/api/produtos/`.
Os mocks, slugs e o `localStorage` do carrinho permanecem intactos.

## Decisões técnicas

### Saldo

Saldo materializado em `Variant.stock_quantity`, começando em zero, protegido
por `CHECK (stock_quantity >= 0)`. Cada alteração grava um `StockMovement`
imutável com saldo anterior, delta assinado, saldo resultante, operador e
`operation_id` único. A soma dos deltas é reconciliável com o saldo.

Toda escrita usa uma transação com `SELECT ... FOR UPDATE` na variante. Duas
retiradas concorrentes não consomem o mesmo saldo. Repetir o mesmo
`operation_id` devolve o movimento existente; payload divergente é conflito.

Movimentos:

- `in`: `quantity` positivo, delta `+quantity`.
- `out`: `quantity` positivo, delta `-quantity`; saldo insuficiente é 409.
- `adjust`: `target_balance` (>= 0) é o saldo contado; delta é a diferença.
  Alvo igual ao saldo atual é recusado por não haver movimento.

O futuro checkout deverá chamar o mesmo serviço, nunca escrever o saldo.

Enquanto a resposta é incerta ou vira conflito, a UI preserva o payload e o
`operation_id` originais, bloqueia tipo/quantidade/motivo e oferece somente o
reenvio idêntico, histórico/saldo atual e o início explícito de um movimento
distinto. Conflito não gira o ID automaticamente.

### SKU

Normalizado no servidor: `strip`, maiúsculas e remoção de todos os espaços.
Aceita `A-Z`, `0-9`, `.`, `_`, `/`, `-`, com até 64 caracteres. O valor
normalizado é o único armazenado e tem constraint única; variante inativada
continua ocupando o SKU, então não há reuso.

### Categoria

Uma FK obrigatória, `on_delete=PROTECT`. Produto novo exige categoria
efetivamente ativa (ela e todos os ancestrais). Produto histórico pode manter
a categoria bloqueada e ser editado sem trocá-la; trocar para uma categoria
bloqueada é recusado. `Product.is_active` não concede acesso público.

### Imagens

`ImageAsset` guarda chave privada gerada pelo servidor, tipo, tamanho,
dimensões, SHA-256 e `operation_id` único. `Product.image` e `Variant.image`
apontam para o asset atual; substituir só troca a referência, sem apagar o
arquivo anterior. O upload é multipart, autenticado, com CSRF.

Validação por bytes e decodificação com Pillow (dependência explícita):
JPEG, PNG ou WebP; até 5 MB; até 6000 px por lado e 24 MP; sem animação.
SVG, HTML e extensão falsa são recusados. A resposta de leitura é autenticada,
`private, no-store`, com `X-Content-Type-Options: nosniff`, e resolve o asset
pelo produto/variante da rota.

Replay de imagem: SHA-256 igual com o asset vigente devolve 200 idempotente;
SHA-256 diferente devolve 409 `operation_conflict`; operação já substituída
devolve 409 `image_operation_replaced` com `current_image`. A URL de sucesso
usa `?v=<asset_id>` e sempre serve o asset que identifica, inclusive após uma
substituição; sem `v`, o endpoint serve o asset vigente.

A UI de imagem, em recuperação incerta, mantém o arquivo e o ID originais,
bloqueia a troca de arquivo e só inicia um novo envio após consultar o estado
atual e confirmar explicitamente. Uploads de produto e variante associam a
resposta ao ID solicitado; resposta atrasada de outro item é ignorada.

A recuperação de imagem usa um marcador em `sessionStorage` com escopo de
usuário, produto e variante. O arquivo não é persistido: após reload, a UI diz
isso explicitamente, exige uma leitura autorizada do detalhe e só libera outro
upload depois que a consulta termina com sucesso. O payload da imagem inclui
`operation_id`; se a imagem vigente tiver o mesmo ID, o envio é confirmado. Se
não tiver, o operador precisa decidir explicitamente por um novo envio.

O estoque usa o mesmo escopo de sessão para guardar `operation_id` e payload.
Após reload ou fechar/reabrir, o diálogo restaura a operação bloqueada, sem
reenvio automático. A recuperação é um novo POST idempotente do payload
original; o servidor é a autoridade e responde replay, conflito ou criação
única. Respostas 2xx sem payload válido são tratadas como incertas.

Falha de storage vira 503 previsível. Escrita no storage não entra no
rollback do banco: se o banco falhar depois do save, o arquivo pode ficar
órfão. O cliente não reenvia sozinho após timeout; reusa o `operation_id`.

## API

- `GET/POST /api/management/products/`
- `GET/PATCH /api/management/products/<id>/`
- `POST /api/management/products/<id>/variants/`
- `GET/PATCH /api/management/products/<id>/variants/<variant_id>/`
- `GET/POST /api/management/products/<id>/variants/<variant_id>/movements/`
- `GET/POST /api/management/products/<id>/image/`
- `GET/POST /api/management/products/<id>/variants/<variant_id>/image/`

Lista de produtos: `q`, `page`, `page_size` (máx. 100), `category`,
`is_active`; resposta `{count, page, page_size, pages, results}`.

Erros: `400 validation_error` com `fields`, `401 authentication_required`,
`403 account_inactive|email_verification_required|admin_access_denied|csrf_failed`,
`404 product_not_found|variant_not_found|image_not_found`,
`409 sku_conflict|insufficient_stock|operation_conflict|request_conflict`,
`413 payload_too_large`, `415 unsupported_media_type`,
`503 storage_unavailable`. Movimento repetido devolve `200` com
`replayed: true`; criação devolve `201`.

Autorização em cada endpoint: sessão, conta ativa, e-mail confirmado e a
permissão `accounts.access_admin_panel`. `is_staff`/`is_superuser` não
substituem a permissão. CSRF em toda escrita.

## UI

`/management/products` reutiliza o gate de identidade de `Management.jsx`:
`ManagementProducts` é remontado com `key={accessKey}`. Lista, busca,
paginação, formulário de produto, variantes, imagem, saldo e diálogo de
movimento/histórico. Enquanto uma escrita está pendente, o editor e as ações
concorrentes ficam bloqueados; respostas atrasadas só aplicam ao token que as
originou.

## Testes

Backend: CRUD, filtros, paginação, categoria bloqueada, SKU, variantes
independentes, estoque zero, entrada/saída/ajuste, insuficiente, motivo,
reversão por novo movimento, idempotência, concorrência real em PostgreSQL,
histórico imutável, autorização/CSRF, imagens válidas/maliciosas, storage
indisponível, substituição sem exclusão e migrations em banco descartável.

Frontend: lista, busca, paginação, criação/edição, duas variantes com SKUs e
saldos distintos, validação, resultado incerto, concorrência, upload/falha,
teclado, troca A→B, A→C, revogação e resposta atrasada. Mocks e pré-checkout
permanecem iguais.

## Chamadas deixadas ao implementador

- Nomes internos seguem `categories` (views Django puras, `private_json`,
  erros `{code, detail, fields}`).
- Paginação por `page`/`page_size`, não por cursor.
- Histórico do ledger é somente leitura; não há endpoint de update/delete.
- Imagem é sempre raster re-codificada? Não: o arquivo original validado é
  servido com o content-type do formato detectado, sem URL pública.
