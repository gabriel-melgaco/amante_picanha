# Melhor Envio: carrinho, compra, etiqueta e webhooks

Data: 2026-12-26

## Intenção

Permitir que a operação administrativa leve um pedido pago até a etiqueta
emitida pelo Melhor Envio sem sair do painel administrativo da Amante
Picanha, e avisar o cliente por e-mail quando o envio for postado e quando
for entregue.

O fluxo escolhido foi a compra direta pela carteira do Melhor Envio
(alternativa 1). A conta já autorizada precisará ser reconectada porque os
escopos atuais cobrem somente conexão, catálogo e cotação.

## Objetivos

- No detalhe do pedido administrativo, para pedido pago, permitir:
  1. informar opcionalmente a chave da NF-e e adicionar o pedido ao
     carrinho do Melhor Envio;
  2. comprar o frete com confirmação explícita do valor;
  3. gerar a etiqueta;
  4. obter e abrir o link de impressão da etiqueta.
- Receber webhooks do Melhor Envio com validação de assinatura e
  idempotência.
- Enviar e-mail ao cliente quando o envio for postado (`order.posted`) e
  quando for entregue (`order.delivered`).
- Mostrar no painel o estado atual do envio, erros sanitizados e link de
  rastreio quando existir.
- Preservar o contrato imutável de `Order` e as regras existentes de
  estoque, pagamento e e-mails.

## Não objetivos

- Cancelar etiqueta, logística reversa, coleta agendada, manifesto ou
  reembolso.
- Emitir NF-e ou gerar DC-e. O campo de NF-e é apenas a chave informada
  pelo operador; sem chave, o envio usa declaração de conteúdo
  (`non_commercial: true`).
- Comprar frete automaticamente quando o pedido é pago. A compra é sempre
  uma ação administrativa explícita.
- Exibir etiqueta ou rastreio na área do cliente nesta fase.
- Automatizar a configuração do webhook no painel do Melhor Envio: a URL
  será cadastrada manualmente pelo operador em Integrações > Área Dev.

## Restrições externas confirmadas na documentação oficial

- Escopos adicionais necessários: `cart-write`, `shipping-checkout`,
  `shipping-generate`, `shipping-print` e `shipping-tracking`. Não
  solicitaremos `cart-read` nem `orders-read`: a consulta de carrinho e a
  listagem de etiquetas não serão usadas nesta fase. Os escopos atuais
  (`users-read`, `shipping-companies`, `shipping-calculate`) deixam de ser
  suficientes e a conexão existente deve pedir reautorização.
- `POST /api/v2/me/cart` exige documento do remetente e destinatário,
  produtos, volumes e `options`; retorna `id` (UUID) e `protocol` do envio.
  O item do carrinho expira em 7 dias.
- Envio comercial exige `options.invoice.key` e inscrição estadual do
  remetente. Envio sem NF-e usa declaração de conteúdo: omitir
  `options.invoice`, enviar `options.non_commercial: true` e
  `from.state_register` vazio ou `"ISENTO"`.
- Correios, J&T, Loggi, Total Express e iMile não aceitam múltiplos volumes
  em uma única chamada de carrinho; cada volume precisa de uma chamada
  própria. Portanto um pedido pode gerar mais de um envio remoto.
- `POST /api/v2/me/shipment/checkout` recebe os IDs dos envios e debita o
  saldo da carteira; retorna compra e envios em `released`. Sem saldo
  suficiente o provedor recusa.
- `POST /api/v2/me/shipment/generate` gera a etiqueta; a geração é
  assíncrona no provedor e recomenda-se esperar antes de imprimir.
- `POST /api/v2/me/shipment/print` retorna uma URL. Em modo privado exige
  sessão no Melhor Envio; para abrir no navegador do operador sem login no
  provedor usaremos `mode: "public"`, deixando claro na UI que o link é
  público.
- `POST /api/v2/me/shipment/tracking` consulta os status atuais por lote.
- Webhooks são enviados para a URL cadastrada no aplicativo do Melhor
  Envio, com `X-ME-Signature` HMAC-SHA256 do corpo bruto usando o secret do
  aplicativo (`MELHOR_ENVIO_CLIENT_SECRET`). O provedor tenta novamente
  até 5 vezes, a cada 15 minutos, e considera falha timeout de 6 segundos.
- Eventos de ciclo de vida: `order.created`, `order.pending`,
  `order.released`, `order.generated`, `order.received`, `order.posted`,
  `order.delivered`, `order.cancelled`, `order.undelivered`,
  `order.paused`, `order.suspended`. Apenas `order.posted` e
  `order.delivered` disparam e-mail ao cliente; os demais apenas atualizam
  o estado do envio.
- O sandbox do Melhor Envio tem instabilidade conhecida na rota
  `/api/v2/me/cart` com OAuth. Os testes automatizados usarão client fake;
  validação real do fluxo completo pode exigir sandbox com agência padrão
  configurada ou produção com envio de baixo valor e cancelamento manual.

## Abordagens consideradas

1. **Compra direta pela carteira no admin (escolhida).** O backend executa
   carrinho, checkout, geração e impressão por endpoints administrativos,
   com estado persistido, idempotência e confirmação explícita antes de
   debitar a carteira.
2. **Somente adicionar ao carrinho e redirecionar para o Melhor Envio.**
   Evita guardar o fluxo de pagamento no backend, mas tira a compra do
   painel e não atende ao pedido de comprar o pedido pela página
   administrativa.

## Modelo de dados

### Configuração de origem (`shipping.ShippingOrigin`)

Adicionar campos versionados à origem de envio:

- `document`: CPF (11 dígitos) ou CNPJ (14 dígitos) do remetente, somente
  dígitos, obrigatório para criar envio.
- `state_register`: inscrição estadual, opcional, texto curto.
- `economic_activity_code`: CNAE, opcional, texto curto.

A serialização, o formulário administrativo de Frete e as validações
seguem o padrão de versão otimista já existente. Para o payload do Melhor
Envio, documento com 11 dígitos vai em `from.document`; com 14 dígitos vai
em `from.company_document`, enviando o outro campo como string vazia.

### Envios (`shipping.MelhorEnvioShipment`)

Um registro por volume/envio remoto, ligado ao pedido:

- `id` UUID.
- `order` FK para `orders.Order` (`PROTECT`,
  `related_name="melhor_envio_shipments"`).
- `environment` (`sandbox`/`production`).
- `attempt` inteiro >= 1 (nova tentativa de carrinho após cancelamento ou
  expiração) e `volume_index` inteiro >= 0; único por
  `(order, attempt, volume_index)`. A UI trabalha com a tentativa mais
  recente; tentativas antigas ficam como histórico.
- `invoice_key` texto de 44 dígitos, opcional. Pode ser corrigido apenas
  enquanto o envio não tem `remote_order_id` e não está em estado incerto.
- `status`: máquina de estados com `cart_preparing`, `cart_failed`,
  `cart_uncertain`, `pending`, `purchase_uncertain`, `released`,
  `generate_uncertain`, `generated`, `received`, `posted`, `delivered`,
  `cancelled`, `undelivered`, `paused`, `suspended`, `expired`.
- `remote_order_id` UUID/string único do Melhor Envio, opcional enquanto
  não confirmado.
- `protocol`, `cart_price` (preço salvo ao adicionar ao carrinho),
  `purchase_price` (valor efetivamente retornado na compra),
  `tracking_code`, `tracking_url`, `last_error_code`, `last_error_at`,
  `status_changed_at`, `cart_requested_at`, `paid_at`, `generated_at`,
  `posted_at`, `delivered_at`, `cancelled_at`, `created_at`,
  `updated_at`, `version`.

Regras de recuperação e estados incertos:

- Antes de chamar o provedor, o envio é gravado com estado
  `cart_preparing` (ou equivalente de compra/geração) e um lease curto,
  impedindo cliques concorrentes. Processo que morrer deixa o lease
  expirar e o estado virar incerto, nunca `pending` por engano.
- Rejeição definitiva do carrinho (`4xx`/`422`) vira `cart_failed`, sem
  ID remoto; o operador pode corrigir a chave de NF-e e tentar de novo.
- Timeout/erro de rede no carrinho vira `cart_uncertain`. Como a API não
  oferece busca confiável do item sem ID, essa tentativa não é repetida
  automaticamente: o painel mostra o aviso para conferir o carrinho no
  Melhor Envio e oferece a ação explícita “Liberar nova tentativa
  (confirmei que não há envio no carrinho)”, que arquiva a tentativa como
  `cart_failed` e cria nova tentativa com novo `attempt`.
- Falha parcial em múltiplos volumes preserva os volumes já criados e
  permite repetir apenas os volumes sem `remote_order_id`, sem duplicar
  os demais.
- `purchase_uncertain` e `generate_uncertain` são resolvidos por
  `sync`/webhook: `sync` consulta `/me/shipment/tracking`; se a compra não
  ocorreu (status remoto ainda `pending`), o envio volta a `pending` e
  pode ser comprado de novo; se ocorreu, vira `released` com o preço
  retornado. Na geração, se o rastreio já mostrar gerado ou posterior,
  resolve para `generated`+; se ainda estiver `released` após consulta
  confirmada, permite nova geração explícita.
- Carrinho expirado (`expired`/`order.expired`) ou cancelado antes de
  postado é estado terminal da tentativa; quando todos os envios ativos
  estiverem terminais sem envio em andamento, o painel permite iniciar
  nova tentativa (`attempt + 1`) com novo carrinho.
- Divergência entre `cart_price` e `purchase_price` não bloqueia a
  etiqueta já paga: persiste os dois valores, grava aviso
  `price_mismatch` visível no painel e mantém o envio `released` para
  geração/impressão. Nunca compra de novo automaticamente.

`tracking_url` só é aceito se for URL `http`/`https` sem credenciais e com
tamanho limitado. Erros do provedor são códigos sanitizados; a mensagem
bruta do provedor não é exibida ao cliente nem gravada sem sanitização.

### Eventos de webhook (`shipping.MelhorEnvioWebhookEvent`)

- `id` UUID, `dedupe_key` único (hash estável de evento + id remoto +
  status + timestamp relevante do payload).
- `event` (ex.: `order.posted`), `remote_order_id`, `status`,
  `payload` sanitizado (somente campos conhecidos e limitados), `status`
  de processamento (`received`, `processing`, `processed`, `ignored`,
  `failed`), `attempts`, `last_error_code`, `received_at`,
  `processed_at`.

Índices para busca por `remote_order_id` e limpeza por retenção.

### E-mails (`orders.OrderEmailNotification`)

Adicionar aos `Kind`:

- `order_posted` — “Pedido enviado”;
- `order_delivered` — “Pedido entregue”.

Novos templates `order_posted_*` e `order_delivered_*` seguem o padrão
atual (texto, HTML, assunto, logo inline, link do pedido), incluindo
nome do comprador, pedido, código de rastreio quando disponível e link de
rastreio quando disponível. A restrição única `(order, kind)` e o
mecanismo de reenvio pendente existente continuam valendo.

## Fluxo administrativo e API

Endpoints administrativos, todos com `admin_user_or_error` e CSRF padrão:

- `GET /api/management/orders/<order_id>/` passa a incluir o resumo
  `melhor_envio` no detalhe do pedido:
  - estado agregado e lista de envios (volume, status, protocolo, preço,
    rastreio, link de rastreio, erros, timestamps);
  - `invoice_key` atual (ou vazio);
  - capacidades calculadas: pode adicionar ao carrinho, comprar, gerar,
    imprimir, sincronizar;
  - motivo objetivo quando bloqueado (pedido não pago, conta não
    conectada/escopos, origem incompleta, serviço desabilitado etc.).
- `POST /api/management/orders/<order_id>/melhor-envio/cart/`
  - corpo `{ "invoice_key": "<44 dígitos opcional>" }`;
  - exige pedido `paid` e nenhum envio em andamento na tentativa atual;
  - usa origem atual, `order.buyer_snapshot`, e-mail do usuário,
    `order.address_snapshot`, `order.service_snapshot.service_external_id`,
    itens e volumes do pedido;
  - para múltiplos volumes, cria um envio local por volume e chama
    `/me/cart` uma vez por volume; produtos de cada volume são derivados
    dos `local_boxes_snapshot` quando o mapeamento for inequívoco; se não
    houver mapeamento seguro, bloqueia com erro claro antes de chamar o
    provedor;
  - cada chamada envia em `options.tags` a tag única
    `amante:<order_uuid>:a<attempt>:v<volume_index>` e a URL do pedido;
  - persiste o ID remoto/protocolo/preço ao confirmar a resposta;
  - timeout/erro de rede após envio fica em `cart_uncertain` e não repete a
    chamada automaticamente; falha definitiva vira `cart_failed`.
- `POST /api/management/orders/<order_id>/melhor-envio/discard-uncertain/`
  - ação explícita com `{ "confirm": true }` para arquivar envios
    `cart_uncertain` como `cart_failed`; nunca chamada automaticamente.
- `POST /api/management/orders/<order_id>/melhor-envio/purchase/`
  - exige `{ "confirm": true }` e mostra o preço antes na UI;
  - exige envios em `pending` (e nenhum estado incerto);
  - chama `/me/shipment/checkout` com todos os IDs remotos do pedido;
  - atualiza `purchase_price`/status/`paid_at`; resposta ambígua vira
    `purchase_uncertain` e bloqueia nova compra até sincronização;
  - se já estiver pago/liberado, responde de forma idempotente sem nova
    cobrança.
- `POST /api/management/orders/<order_id>/melhor-envio/generate/`
  - exige envios em `released` ou já `generated`;
  - chama `/me/shipment/generate` por lote e interpreta o mapa de status
    por ID; atualiza `generated_at`/status; resposta idempotente se já
    gerado;
  - timeout/erro de rede vira `generate_uncertain` e só é resolvido por
    sincronização/webhook.
- `POST /api/management/orders/<order_id>/melhor-envio/print/`
  - exige etiquetas geradas;
  - chama `/me/shipment/print` com `mode: "public"` e devolve `{ "url": ... }`
    validada como URL do provedor; não persiste o link público.
- `POST /api/management/orders/<order_id>/melhor-envio/sync/`
  - consulta `/me/shipment/tracking` para envios com ID remoto e atualiza
    status/rastreio; para estados incertos de compra/geração aplica as
    regras de recuperação acima.

Preço exibido na confirmação vem do `cart_price` salvo ao adicionar ao
carrinho; a compra nunca é disparada por clique duplo (lock por pedido e
checagem de estado dentro da transação, com chamada ao provedor fora da
transação). Se o provedor retornar preço divergente no checkout, o estado
e o valor retornados são persistidos em `purchase_price`, o aviso
`price_mismatch` fica visível e não há nova compra automática.

### UI administrativa

- Página **Frete**: três novos campos de origem (CPF/CNPJ, inscrição
  estadual, CNAE) com validação e hint de que CPF/CNPJ é obrigatório para
  emitir envio.
- Página **Pedidos**, no detalhe:
  - seção “Envio pelo Melhor Envio”;
  - pedido não pago: aviso de que o envio fica disponível após pagamento;
  - pedido pago: campo opcional “Chave da NF-e (44 dígitos)” e botão
    “Adicionar ao carrinho”; aviso de que sem NF-e será usada declaração
    de conteúdo;
  - estado do envio, protocolo, preço, rastreio/link e erros;
  - botão “Comprar frete” abre confirmação inline com valor e aviso de
    débito na carteira; só o botão de confirmar envia `confirm: true`;
  - botões “Gerar etiqueta” e “Obter link de impressão”; o link abre em
    nova aba com `rel="noopener noreferrer"`;
  - botão “Atualizar status” quando houver ID remoto ou estado incerto;
  - em `cart_uncertain`, aviso para conferir o carrinho no Melhor Envio e
    ação explícita “Liberar nova tentativa (confirmei que não há envio no
    carrinho)”; em `price_mismatch`, aviso do valor do carrinho versus
    valor cobrado, mantendo etiqueta disponível.
- Todos os textos de erro novos são sanitizados e testados.

## Webhook

- Endpoint público `POST /api/shipping/webhooks/melhor-envio/`
  (`csrf_exempt`), sem autenticação de sessão.
- Limite de corpo configurável (padrão 64 KiB), somente JSON objeto.
- Lê o corpo bruto, exige `X-ME-Signature` e compara em tempo constante
  HMAC-SHA256 (base64 ou hex) usando `MELHOR_ENVIO_CLIENT_SECRET`; sem
  assinatura válida responde 401/403 e não grava evento.
- Valida `event` e `data` com campos conhecidos e tamanhos limitados
  (id, protocol, status, tracking, self_tracking, tracking_url, tags e
  timestamps). Eventos desconhecidos são gravados como ignorados e
  respondem 200.
- Localiza o envio pelo `data.id`; se necessário, usa `tags` como
  fallback, aceitando somente o formato
  `amante:<order_uuid>:a<attempt>:v<volume_index>` (nunca só o ID do
  pedido), para distinguir volumes e tentativas. Evento sem envio local é
  ignorado com 200 e sem e-mail.
- Deduplica por `dedupe_key`, grava e enfileira task Celery; responde 200
  rapidamente para caber no timeout de 6 segundos do provedor.
- A task aplica a seguinte matriz de transição, usando o timestamp do
  evento/status quando presente (senão `received_at`) e ignorando eventos
  mais antigos que `status_changed_at`:
  - progressão linear permitida (inclusive saltos para frente):
    `pending` → `released` → `generated` → `received` → `posted` →
    `delivered`;
  - `undelivered`, `paused` e `suspended` são estados de exceção não
    terminais: podem suceder um estado não terminal/postado se o evento
    for mais novo, e podem voltar para `posted`/`delivered` em evento
    posterior mais novo;
  - `cancelled` é terminal a partir de estados não entregues; `expired` é
    terminal para carrinho/etiqueta não utilizada; `delivered` é final e
    não regride; eventos tardios não sobrescrevem estado terminal mais
    novo;
  - estado desconhecido no payload é ignorado sem alterar o envio;
  - `purchase_uncertain`/`generate_uncertain` são resolvidos pelo status
    autoritativo recebido, seguindo a mesma matriz.
- Após qualquer atualização de status (webhook ou sync), reavalia os
  e-mails do pedido. Considera-se envio ativo todo envio da tentativa
  atual que não esteja em `cancelled`, `expired` ou `cart_failed`.
  - e-mail de postagem: existe ao menos um envio ativo e todos os ativos
    estão em `posted` ou `delivered`;
  - e-mail de entrega: existe ao menos um envio ativo e todos os ativos
    estão em `delivered`;
  - a reavaliação roda também em `cancelled`, `expired`, `undelivered`,
    `paused` e `suspended`, para não suprimir nem antecipar e-mails
    quando um volume muda de estado;
  - a unicidade por `(order, kind)` garante no máximo um e-mail de cada
    tipo por pedido.
- Task de limpeza diária remove eventos antigos conforme retenção
  configurável, no mesmo padrão dos webhooks de pagamento.

## Segurança e confiabilidade

- Tokens e segredos nunca saem do backend; logs não incluem payload bruto
  sensível nem tokens.
- Todas as chamadas ao Melhor Envio usam o cliente existente com refresh
  de token, timeout, limites de resposta, validação estrita de resposta e
  mapeamento de erro para códigos sanitizados.
- Compra e geração são idempotentes por estado persistido; operações
  ambíguas não repetem automaticamente.
- Escritas administrativas concorrentes no mesmo pedido são serializadas.
- Webhook não confia em tags/IDs sem assinatura válida.
- Nenhum dado histórico de pedidos existentes é alterado por migração.

## Estratégia de testes

- Backend:
  - cliente Melhor Envio: payload de carrinho com PF/PJ, com NF-e e sem
    NF-e, produtos/volumes, checkout, generate, print, tracking, limites e
    erros/timeouts;
  - serviços administrativos: permissões, pedido não pago bloqueado,
    idempotência, concorrência, estados incertos, múltiplos volumes,
    validação de chave NF-e e origem;
  - webhook: assinatura válida/inválida, base64/hex, retries/duplicidade,
    evento atrasado, evento desconhecido, sem envio local;
  - e-mails: templates, contexto de rastreio, disparo uma vez por pedido,
    status/kind constraints e reenvio pendente;
  - origem: novos campos e versão.
- Frontend:
  - validadores de contrato do detalhe administrativo e dos novos
    endpoints;
  - seção de envio no detalhe: estados, campo NF-e opcional, confirmação
    de compra, botões por estado, erros e link de impressão;
  - formulário de origem com novos campos.
- Executar suítes `shipping`, `orders`, frontend e build; validar o fluxo
  real apenas em sandbox quando a rota de carrinho estiver operacional,
  documentando a limitação conhecida do sandbox.

## Pré-requisitos operacionais

- No aplicativo do Melhor Envio (Área Dev): adicionar os novos escopos e
  cadastrar a URL pública do webhook
  `https://<host-da-api>/api/shipping/webhooks/melhor-envio/`.
- Reconectar a conta do Melhor Envio no administrativo para obter os
  escopos novos.
- Preencher CPF/CNPJ do remetente na origem de envio; para NF-e, preencher
  inscrição estadual quando aplicável e informar a chave por pedido.
- Em produção, garantir saldo na carteira do Melhor Envio antes da primeira
  compra. Em sandbox, observar a instabilidade conhecida da rota de
  carrinho.

## Status de implementação

Implementado em 2026-12-26 na branch `feat/melhor-envio-fulfillment`
(Tasks 1–10), com cliente, modelos/migrations, serviços de fulfillment,
webhook assinado + tasks/limpeza, e-mails de postagem/entrega, API/serializer
administrativo e seção no detalhe do pedido no frontend. A documentação
operacional, as variáveis de webhook e o roteiro de teste manual estão em
`deploy/README.md` (seção "Melhor Envio: compra de etiqueta e webhooks") e
`deploy/.env.example`.

Decisões finais:

- Compra, geração e impressão são sempre ações administrativas explícitas;
  não há tarefa periódica de compra/cobrança/cancelamento de etiqueta nem
  emissão de NF-e/DC-e.
- `cart_uncertain` não é repetido automaticamente e exige conferência manual
  no painel do Melhor Envio seguida da ação explícita de liberar nova
  tentativa; `purchase_uncertain`/`generate_uncertain` são resolvidos por
  `sync` ou webhook.
- O webhook é cadastrado manualmente pelo operador na Área Dev do mesmo
  aplicativo que gera etiquetas, na URL pública
  `https://<host>/api/shipping/webhooks/melhor-envio/`.
- A validação real contra sandbox/produção permanece manual: o CI usa
  cliente fake e não há credenciais/saldo. Pré-requisitos: escopos novos +
  reconexão da conta, documento do remetente (e inscrição estadual quando
  com NF-e), saldo da carteira em produção, URL pública do webhook acessível
  e backend de e-mail real; observar a instabilidade conhecida do sandbox em
  `/api/v2/me/cart`.
