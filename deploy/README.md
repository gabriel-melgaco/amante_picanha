# Deploy com Docker e Cloudflare Tunnel

Este diretório descreve como rodar o site React, a API Django, o PostgreSQL e o
MinIO no `melgaserver` e publicar o site por um Cloudflare Tunnel. O caminho de
produção é `/home/melgaserver/amante_picanha`; o 127.0.0.1 não abre porta
pública no host.

## O que roda

- `web`: imagem estática (build Vite + Nginx), escutando na porta 80 do
  container; publica `127.0.0.1:8081` no host e encaminha `/api/`, `/admin/` e
  `/static/` para `api:8000`.
- `api`: Django com `accounts` e `clients`; o entrypoint executa `migrate`
  antes de iniciar o servidor.
- `redis`: broker do Celery, sem porta publicada no host.
- `celery-worker` e `celery-beat`: usam a mesma imagem/env da API; o beat usa
  `django_celery_beat.schedulers:DatabaseScheduler` (agenda persistida no
  PostgreSQL). O worker registra as tarefas de pagamento
  (`payments.tasks.process_payment_webhook_event`,
  `payments.tasks.reconcile_pending_payments` e
  `payments.tasks.cleanup_payment_webhook_events`), recebe os webhooks
  assinados do Melhor Envio (`shipping.tasks.process_melhor_envio_webhook_event`)
  e limpa os eventos antigos (`shipping.tasks.cleanup_melhor_envio_webhook_events`).
  O beat mantém os agendamentos de pagamento, a limpeza diária dos webhooks do
  Melhor Envio, a manutenção do token OAuth, a sincronização diária do catálogo
  e a expiração de pedidos. Não há tarefas automáticas de cobrança, reembolso ou
  etiqueta.
- `db`: PostgreSQL 17 com o volume `pgdata`.
- `minio` e `minio-init`: storage S3 das imagens/objetos.
- `cloudflared`: opcional, no profile `tunnel`, conecta o hostname público ao
  serviço `web:80`.
- O catálogo usa dados demonstrativos por padrão (`VITE_USE_MOCKS=true`); a
  autenticação e o cadastro de clientes usam a API real quando a flag
  `ACCOUNTS_API_ENABLED=true`.

## Pré-requisitos

No `melgaserver`: Docker 24+ e Docker Compose v2. O servidor atual tem Docker
28 e Compose 2.34. Para um tunnel nomeado, é preciso uma conta Cloudflare com
um domínio e um tunnel criado no Zero Trust.

```bash
ssh melgaserver
docker --version
docker compose version
```

## Caminho no servidor

O stack de produção usa o projeto Compose `amante_picanha` e o checkout
operacional em `/home/melgaserver/amante_picanha`:

```bash
ssh melgaserver
cd ~/amante_picanha
docker compose ps
```

O workflow de deploy usa esse diretório apenas para ler o `.env` e identificar
o projeto/volumes. Ele constrói as imagens a partir do checkout exato do
runner, sem `git pull`, autostash, reset ou clean no checkout operacional.
`OPS_DIR` e `ENV_FILE` podem sobrescrever esses caminhos em um ensaio isolado.

## Obter o código

A branch de produção é `develop`:

```bash
git clone --branch develop https://github.com/gabriel-melgaco/amante_picanha.git \
  ~/amante_picanha
```

Em uma instalação existente, o checkout operacional não deve ser atualizado à
mão como parte do deploy. O CD constrói a revisão aprovada no workspace do
runner e mantém o `.env` existente.

## Configurar o ambiente

Na raiz do projeto no servidor:

```bash
cp deploy/.env.example .env
chmod 600 .env
${EDITOR:-nano} .env
```

Valores principais:

- `VITE_USE_MOCKS=true`: mantém o catálogo demonstrativo.
- `VITE_API_URL=/api/produtos/`: só é usado quando os mocks são desligados.
- `WEB_BIND=127.0.0.1:8081` e `API_BIND=127.0.0.1:8001`: portas do host;
  mantenha em localhost.
- `DJANGO_DEBUG=false`, `DJANGO_SECRET_KEY` forte e
  `DJANGO_ALLOWED_HOSTS` com o domínio público e `localhost`.
- `ACCOUNTS_API_ENABLED=true`: libera auth e clientes. Com `false`, as rotas
  privadas respondem 503 JSON (esperado); não ative a flag só para fazer um
  teste passar.
- `CELERY_BROKER_URL=redis://redis:6379/0`: broker do worker e do beat; sem
  essa variável os serviços Celery falham fechado ao iniciar. O cache Django
  continua em LocMem e não usa Redis.
- `TUNNEL_TOKEN=`: preencha apenas para o tunnel nomeado.

As variáveis `VITE_*` são gravadas no build. O deploy automático reconstrói
`web` e `api` a partir do `.env` atual, sem copiar o arquivo para o contexto
Docker (ele já está no `.dockerignore`).

### Melhor Envio (Fases 2 a 4 — OAuth, catálogo, cotação e pedido local)

A integração vem desligada por padrão (`MELHOR_ENVIO_ENABLED=false`): o
projeto sobe normalmente e a tela `/management/shipping` mostra o card
desativado. Para habilitar:

1. Em [Área Dev do Melhor Envio](https://app.melhorenvio.com.br/integracoes/area-dev)
   (em sandbox use `https://app-sandbox.melhorenvio.com.br/integracoes/area-dev`),
   crie um aplicativo apontando a URL de redirecionamento exatamente para
   `https://<domínio-público>/api/management/shipping/melhor-envio/callback/`
   (em produção precisa ser HTTPS e idêntica à `MELHOR_ENVIO_REDIRECT_URI`).
   Para testes locais em sandbox, `http://localhost:8000/api/management/shipping/melhor-envio/callback/`
   também é aceito, desde que seja exatamente o valor cadastrado no aplicativo.
2. Preencha somente no `.env` do servidor (nunca em variáveis `VITE_*`, no
   repositório ou em logs):
   `MELHOR_ENVIO_ENABLED=true`, `MELHOR_ENVIO_ENVIRONMENT=sandbox|production`,
   `MELHOR_ENVIO_CLIENT_ID`, `MELHOR_ENVIO_CLIENT_SECRET`,
   `MELHOR_ENVIO_REDIRECT_URI`, `MELHOR_ENVIO_USER_AGENT`,
   `MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS` e os timeouts
   `MELHOR_ENVIO_CONNECT_TIMEOUT_SECONDS` / `MELHOR_ENVIO_READ_TIMEOUT_SECONDS`.
   O `User-Agent` deve identificar a aplicação e um contato de suporte.
3. Gere uma chave Fernet URL-safe (por exemplo com
   `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).
   `MELHOR_ENVIO_TOKEN_ENCRYPTION_KEYS` aceita várias chaves separadas por
   vírgula: a primeira cifra tokens novos e todas podem decifrar, então para
   rotacionar coloque a chave nova na frente e remova a antiga depois que a
   tarefa de manutenção renovar os tokens. Nunca derive a chave de
   `DJANGO_SECRET_KEY`.
4. Com a integração habilitada, configuração inválida ou incompleta faz o
   backend falhar fechado no boot com mensagem sem imprimir segredos. As únicas
   URLs usadas são as fixas de `sandbox` (`https://sandbox.melhorenvio.com.br`)
   e `production` (`https://melhorenvio.com.br`).
5. Scopes solicitados: `users-read`, `shipping-companies`,
   `shipping-calculate`, `cart-write`, `shipping-checkout`,
   `shipping-generate`, `shipping-print` e `shipping-tracking`. Tokens
   emitidos antes das novas fases não recebem os novos escopos
   automaticamente: o painel mostra **Reautorização necessária** e a conta
   precisa ser reautorizada (botão **Reautorizar**) antes de cotar, comprar
   frete ou gerar etiqueta. `celery-worker` e `celery-beat` precisam estar
   ativos para renovar tokens antes do vencimento e sincronizar o catálogo;
   os tokens ficam cifrados no banco e nunca são enviados ao frontend ou aos
   argumentos das tarefas.
6. A administradora com grant explícito acessa `/management/shipping`, clica em
   **Conectar**, autoriza no Melhor Envio e é redirecionada de volta à mesma
   tela. A sincronização cria transportadoras/serviços novos como
   **desabilitados localmente**; serviços ausentes da resposta ficam
   indisponíveis sem apagar o histórico. A escolha local de habilitar/desabilitar
   sobrevive às próximas sincronizações.
7. **Desconectar** exige confirmação, apaga os tokens e metadados de conta
   locais e mantém o histórico de transportadoras/serviços marcado como
   indisponível. O Melhor Envio não documenta endpoint de revogação de token:
   se precisar revogar o acesso, faça-o também no painel do Melhor Envio.
8. **Webhooks**: cadastre no painel do Melhor Envio a URL pública
   `https://<domínio-público>/api/shipping/webhooks/melhor-envio/`. O endpoint
   é público, sem sessão/CSRF, aceita apenas `POST` com `Content-Type:
   application/json` e exige o header `X-ME-Signature` (HMAC-SHA256 do corpo
   bruto com `MELHOR_ENVIO_CLIENT_SECRET`, em base64 ou hexadecimal). Com a
   integração desligada ou incompleta ele responde 503 e não grava eventos.
   `MELHOR_ENVIO_WEBHOOK_MAX_BODY_BYTES` (padrão 65536) limita o corpo,
   `MELHOR_ENVIO_WEBHOOK_RETENTION_DAYS` (padrão 30) define a retenção de
   eventos processados/ignorados removidos pela tarefa diária
   `shipping.tasks.cleanup_melhor_envio_webhook_events` e
   `MELHOR_ENVIO_WEBHOOK_MAX_ATTEMPTS` (padrão 5) limita as tentativas de
   processamento.

A Fase 3 expõe a cotação autenticada em `POST /api/shipping/quotes/` (com
CSRF, limite de corpo, rate limit por usuário/IP e leitura proprietária em
`GET /api/shipping/quotes/<id>/`) e mostra os serviços habilitados no
pré-checkout. As variáveis opcionais `SHIPPING_QUOTE_API_MAX_BODY_BYTES`,
`SHIPPING_QUOTE_RATE_LIMIT_USER`, `SHIPPING_QUOTE_RATE_LIMIT_IP` e
`SHIPPING_QUOTE_RATE_WINDOW_SECONDS` ajustam os limites da cotação sem alterar
os limites existentes. `POST /api/shipping/quotes/estimate/` oferece uma
estimativa pública por CEP (`postal_code` e `items`) para a página do anúncio,
sem sessão, perfil, endereço salvo ou persistência de `ShippingQuote`, usando
os mesmos limites de corpo e rate limit por IP.

A Fase 4 adiciona a confirmação explícita do pedido local em `POST /api/orders/`
(somente `quote_id`, `service_id` e `operation_id`, com recontagem do frete e
reserva temporária de estoque/limite comercial), leitura e cancelamento
proprietários, e gestão administrativa em `/management/orders`. O pedido nasce
como **Aguardando pagamento** e nunca é marcado como pago nesta fase; nenhum
pagamento é cobrado, nenhuma etiqueta é comprada, nenhum movimento de saída de
estoque é gravado e o carrinho do Melhor Envio não é usado. A tarefa periódica
`orders.tasks.expire_pending_orders` (a cada 60 segundos, em lotes) expira
reservas vencidas de forma idempotente. `ORDERS_API_MAX_BODY_BYTES`,
`ORDERS_OPERATION_LEASE_SECONDS`, `ORDERS_OPERATION_WAIT_SECONDS` e
`ORDERS_EXPIRY_BATCH_SIZE` são opcionais.

### Melhor Envio: compra de etiqueta e webhooks

No detalhe do pedido administrativo (`/management/orders`), pedidos pagos
podem ser levados até a etiqueta emitida pelo Melhor Envio: informar
opcionalmente a chave da NF-e (44 dígitos) e **Adicionar ao carrinho**,
**Comprar frete** com confirmação explícita do valor, **Gerar etiqueta** e
**Obter link de impressão**. A compra e a geração **não são automáticas**:
nenhuma tarefa ou mudança de status paga frete ou gera etiqueta, não há
cobrança/reembolso automático de etiqueta e não há cancelamento de etiqueta
nem emissão de NF-e/DC-e pelo sistema. A compra debita o saldo da carteira
do Melhor Envio e só acontece com `confirm: true` no diálogo de confirmação.

Pré-requisitos manuais:

1. **Escopos e reconexão**: no aplicativo da Área Dev, adicione os escopos
   `cart-write`, `shipping-checkout`, `shipping-generate`, `shipping-print`
   e `shipping-tracking` (além dos já usados `users-read`,
   `shipping-companies` e `shipping-calculate`). Depois reconecte a conta em
   `/management/shipping`: uma conexão com os escopos antigos aparece como
   **Reautorização necessária** e bloqueia as ações de envio até clicar em
   **Reautorizar**.
2. **Webhook**: em **Integrações > Área Dev**, no mesmo aplicativo que gera
   as etiquetas, cadastre manualmente a URL pública
   `https://<host>/api/shipping/webhooks/melhor-envio/` (hostname público da
   API/site, acessível pelo Melhor Envio). O endpoint é público, sem
   sessão/CSRF, e exige `X-ME-Signature` (HMAC-SHA256 do corpo bruto com
   `MELHOR_ENVIO_CLIENT_SECRET`, em base64 ou hexadecimal). O sistema não
   cadastra o webhook pelo painel. Eventos `order.posted` e `order.delivered`
   disparam os e-mails "Pedido enviado" e "Pedido entregue"; os demais apenas
   atualizam o estado do envio.
3. **Documento do remetente**: na página **Frete**, preencha CPF (11 dígitos)
   ou CNPJ (14 dígitos) em **CPF/CNPJ**; é obrigatório para criar o envio.
   CNAE é opcional; a inscrição estadual é opcional sem NF-e, mas obrigatória
   quando a chave da NF-e é informada no pedido. Sem chave, o envio usa
   declaração de conteúdo (`non_commercial: true`, sem
   `options.invoice`).
4. **Saldo**: em produção, garanta saldo suficiente na carteira do Melhor
   Envio antes da primeira compra; sem saldo o provedor recusa o checkout. O
   valor confirmado vem do preço salvo ao adicionar ao carrinho; se o valor
   cobrado divergir, o envio continua liberado para etiqueta com o aviso
   `price_mismatch` e não há nova compra automática.
5. **Sandbox**: a rota `/api/v2/me/cart` tem instabilidade conhecida com OAuth
   no sandbox (pode exigir agência padrão configurada). Os testes
   automatizados usam cliente fake; a validação real do fluxo completo pode
   exigir sandbox com a rota operacional ou produção com envio de baixo valor
   e cancelamento manual no painel do Melhor Envio.

Variáveis da integração (opcionais, com defaults no backend; também em
`deploy/.env.example`):

- `MELHOR_ENVIO_WEBHOOK_MAX_BODY_BYTES` (`65536`): limite do corpo JSON do
  webhook.
- `MELHOR_ENVIO_WEBHOOK_RETENTION_DAYS` (`30`): retenção de eventos
  processados/ignorados, removidos diariamente por
  `shipping.tasks.cleanup_melhor_envio_webhook_events` (o beat precisa estar
  ativo).
- `MELHOR_ENVIO_WEBHOOK_MAX_ATTEMPTS` (`5`): máximo de tentativas de
  processamento de um evento pelo worker.

Comportamento de incerteza e volumes:

- Um pedido com múltiplos volumes gera uma chamada de carrinho por volume
  (transportadoras como Correios, J&T, Loggi, Total Express e iMile não
  aceitam vários volumes em uma única chamada), com estado agregado no
  detalhe do pedido.
- Timeout/erro de rede/erro 5xx após enviar o carrinho deixa o envio em
  `cart_uncertain` e a chamada **não** é repetida automaticamente. Confira o
  carrinho no painel do Melhor Envio; só depois de confirmar que não há envio
  criado use **Liberar nova tentativa (confirmei que não há envio no
  carrinho)**, que arquiva a tentativa e cria outra.
- `purchase_uncertain` e `generate_uncertain` são resolvidos com **Atualizar
  status** (`sync`, consulta `/me/shipment/tracking` e também reavalia os
  e-mails) ou pelo webhook; não repita compra/geração antes de sincronizar.
  Eventos de postagem/entrega recebidos por `sync` também disparam os e-mails
  do pedido.
- Itens do carrinho expiram em 7 dias no Melhor Envio; tentativa cancelada ou
  expirada pode ser refeita com nova tentativa.
- O link de impressão usa `mode: "public"` (link público temporário do
  provedor) e não é persistido no banco. Erros exibidos são códigos
  sanitizados; a mensagem bruta do provedor não é mostrada.

Comandos de verificação:

```bash
cd api && python manage.py check && python manage.py makemigrations --check --dry-run && python manage.py test shipping orders --noinput
cd web && npm test -- --run && npm run lint && npm run build
git diff --check
```

Roteiro de teste manual (sandbox, ou produção com envio de baixo valor e
cancelamento manual no painel do Melhor Envio):

1. Configure o `.env`, reautorize a conta em `/management/shipping`, confira
   os escopos concedidos na tela e cadastre a URL do webhook no aplicativo.
2. Na página **Frete**, salve CPF/CNPJ do remetente (e inscrição estadual se
   for testar com NF-e).
3. Escolha um pedido pago de teste em `/management/orders`, preencha ou deixe
   vazia a chave da NF-e e clique em **Adicionar ao carrinho**; confira
   protocolo, preço e estado `pending`.
4. Clique em **Comprar frete** e confirme o débito na carteira; verifique o
   saldo debitado no Melhor Envio e o estado `released`.
5. Clique em **Gerar etiqueta**; a geração é assíncrona no provedor. Use
   **Atualizar status** se necessário e depois **Obter link de impressão**.
6. Aguarde os eventos de postagem/entrega (ou force o ciclo em sandbox) e
   confira os e-mails "Pedido enviado"/"Pedido entregue"; com webhook
   cadastrado e HTTPS público ativo, o estado deve atualizar sem clique
   manual.
7. Em produção, cancele manualmente a etiqueta/pedido de teste no painel do
   Melhor Envio; o sistema não cancela etiquetas.

Limitações de verificação manual: o sandbox pode falhar em
`/api/v2/me/cart`; o webhook só é entregue se a URL pública estiver
cadastrada e acessível; o fluxo real depende de agência/contrato e saldo da
conta; e-mails dependem do backend de e-mail configurado (em
desenvolvimento o backend dummy não envia).

## Subir a aplicação (primeira instalação ou ensaio)

```bash
docker compose up -d --build --wait
docker compose ps
curl -I http://127.0.0.1:8081
```

O `--wait` espera os healthchecks; o `web` só fica `healthy` quando o Nginx
responde. O `cloudflared` não sobe sem o profile `tunnel`. Em produção, depois
da primeira instalação, use o CD: ele faz backup, migrate e publica a API antes
do frontend, com os gates descritos abaixo.

Para ver logs:

```bash
docker compose logs -f web api
```

## Tunnel nomeado (URL estável)

1. No Cloudflare Zero Trust, abra **Networks → Tunnels → Create a tunnel**.
2. Escolha **Cloudflared**, dê um nome (por exemplo, `amante-picanha`) e copie
   o token.
3. Adicione um **Public Hostname** com o subdomínio desejado; em **Service**,
   use `HTTP` e `web:80` (não `localhost`, porque o `cloudflared` roda na rede
   do Compose).
4. Coloque o token no `.env`:

   ```bash
   TUNNEL_TOKEN=cole-o-token-aqui
   ```

5. Suba o profile:

   ```bash
   docker compose --profile tunnel up -d --build
   docker compose logs -f cloudflared
   ```

6. A Cloudflare cria o DNS do hostname. O site fica disponível em
   `https://seu-subdominio.seudominio.com`.

Se `cloudflared` reiniciar em loop, confira o token e o hostname público. O
serviço local do tunnel é `web:80`; a porta `127.0.0.1:8081` do host não é
usada por esse container.

## Quick tunnel (demo temporária)

Sem conta, domínio ou token. Mantenha o `web` rodando e inicie o `cloudflared`
no host:

```bash
docker compose up -d --build web
docker run --rm --network host cloudflare/cloudflared:latest \
  tunnel --url http://127.0.0.1:8081
```

A URL `https://algo-aleatorio.trycloudflare.com` aparece no log. Ela muda a
cada execução, não tem SLA e serve só para demonstração. O processo precisa
ficar rodando; use `tmux`/`screen` ou um serviço se quiser mantê-lo.

## Atualizar o deploy

O caminho normal é o CD: push em `develop` → CI → deploy daquele SHA exato no
runner self-hosted. Não atualize o checkout operacional com `git pull` nem
rode `docker compose up --build` à mão para publicar uma revisão; isso pode
entregar uma revisão diferente da aprovada.

Para uma execução manual de emergência, use um checkout limpo e exato (não o
checkout operacional) e o mesmo projeto/env:

```bash
cd /caminho/do/checkout/limpo
test "$(git rev-parse HEAD)" = "$DEPLOY_SHA"
test -z "$(git status --porcelain)"
DEPLOY_SHA="$DEPLOY_SHA" COMPOSE_PROJECT=amante_picanha \
  python3 deploy/release.py
```

O script recusa checkout sujo, SHA divergente, revisão mais antiga que a última
publicada com sucesso, `.env` legível por grupo/outros e backup/estado dentro
do checkout de release ou do diretório operacional. Ele nunca faz pull, stash,
reset ou clean no checkout operacional.

## Django admin

O Nginx encaminha `/admin/`, `/static/` e `/api/` para `api:8000`. Sem esse
proxy, o `try_files` da SPA devolve o `index.html` do React em `/admin/`.

O host público precisa estar em `DJANGO_ALLOWED_HOSTS`. Os estáticos do
admin são coletados no build da imagem da API (`collectstatic`) e servidos
pelo WhiteNoise em `/static/`; com `DJANGO_DEBUG=false` eles continuam
funcionando.

O admin continua sendo uma área Django separada da API de contas; não há
painel React nesta fase.

## Saúde e diagnóstico

```bash
docker compose ps
docker compose logs -f web api celery-worker celery-beat redis
docker compose logs -f cloudflared
docker inspect --format '{{.State.Health.Status}}' "$(docker compose ps -q web)"
```

O healthcheck da API (`manage.py check`) prova apenas que o processo importa a
configuração; ele **não** prova HTTP, migrations aplicadas ou schema atualizado.
O CD usa gates reais: label da imagem em execução, `migrate --check`, tabelas e
constraints de `clients`, e HTTP pelo Nginx.

Problemas comuns:

- **Build não acha `assets/`**: rode o build na raiz do repositório, não em
  `web/`; o Dockerfile usa a raiz como contexto.
- **Porta em uso**: troque `WEB_BIND`/`API_BIND` no `.env`.
- **Tunnel 502**: o hostname público precisa apontar para `http://web:80` e o
  `web` precisa estar `healthy`.
- **Catálogo com erro**: se `VITE_USE_MOCKS=false`, a URL de produtos precisa
  existir e responder; o catálogo ainda não usa a API de clientes.
- **Token inválido**: gere um novo token no tunnel e recrie o container.
- **API 502 pelo Nginx**: confira `docker compose logs api`; recriar o `web`
  renova a resolução de `api:8000`.

## CI/CD (GitHub Actions)

Todo push para `develop` ou `main`, e todo PR, roda o CI em runners do GitHub:

- `ci`: `npm ci`, testes (vitest), lint (oxlint) e build (Vite).
- `api`: `manage.py check`, `makemigrations --check --dry-run`, `migrate` e a
  suíte Django (`manage.py test`) com PostgreSQL de serviço.
- `deploy-check`: compila `deploy/release.py`, roda os testes de orquestração
  com Docker falso e valida a sintaxe do workflow. Não usa o Docker do host.

O job `deploy` só existe para **push na `develop`**, depende de `ci`, `api` e
`deploy-check`, e roda no runner self-hosted
`[self-hosted, melgaserver]`. PRs, forks e pushes na `main` não passam por ele
e não recebem segredos.

### Serialização e revisão exata

A concorrência global do workflow foi removida. Cada job de CI tem seu próprio
grupo `ci-*-${github.ref}` com cancelamento; o deploy usa o grupo
`deploy-amante-picanha` com `cancel-in-progress: false`. Assim, um push novo
não cancela backup/migrations/publicação em andamento: o GitHub mantém no
máximo uma execução pendente e a substitui pela mais nova. O script também
toma um `flock` no diretório de estado; uma execução manual concorrente falha
antes de tocar em serviços.

O deploy faz checkout com `fetch-depth: 0`, confere `git rev-parse HEAD` contra
`DEPLOY_SHA` e exige árvore limpa. Ele constrói a partir desse checkout do
runner, nunca do checkout operacional. Não há `git pull`, autostash, reset ou
clean em `~/amante_picanha`. As duas imagens recebem o label
`org.opencontainers.image.revision=<SHA>` e a tag `:git-<SHA>`; o estado
registra os IDs. Antes de publicar, o script recusa um SHA que seja ancestral da última
revisão publicada com sucesso, evitando que uma execução antiga sobrescreva uma
mais nova.

### Sequência do release

O comando é `python3 deploy/release.py` (workflow) e ele executa:

1. **Preflight**: valida `.env` (fora do checkout, modo sem grupo/outros),
   projeto/volume `amante_picanha_pgdata`, rede, `db` pronta e ordem do SHA.
2. **Build**: `api` e `web` completos antes de qualquer troca de serviço. Falha
   de build para o deploy sem tocar em containers.
3. **Inspeção com a imagem nova**, sempre com
   `compose run --entrypoint ...`: `manage.py check`,
   `makemigrations --check --dry-run`, `migrate --plan`, confirmação de que a
   API aponta para o banco do serviço e de que `/api/clients/me/` resolve.
   Nenhum desses comandos executa migrations.
4. **Referências anteriores**: guarda container, imagem e tag
   `amante-picanha-{api,web}:rollback-<serviço>-<UTC>-<run>` por serviço
   publicado (`api`, `web`, `celery-worker`, `celery-beat`); também grava um
   JSON no diretório de estado. Worker e beat compartilham a imagem da API no
   build, mas cada serviço mantém seu próprio snapshot para rollback.
5. **Backup**: `pg_dump --format=custom` dentro do container `db`, antes de
   qualquer DDL, com `pg_restore --list` e SHA-256. Arquivo e metadados ficam
   em `~/backups/amante_picanha/` (modo 600; fora do checkout). Não há limpeza
   automática de backups.
6. **Migrations explícitas**: `compose run --rm --no-deps --entrypoint python
   api manage.py migrate --noinput` com a imagem nova. O entrypoint normal da
   API também roda `migrate`, mas só depois, ao iniciar o container; é uma
   segunda execução sequencial sem pendências, não um migrador concorrente.
   Todos os comandos de inspeção sobrescrevem o entrypoint justamente para não
   migrar por acidente.
7. **Publicação em ordem**: recria `api` e espera health `healthy` + HTTP real em
   `127.0.0.1:8000` (401 JSON com a flag ligada, ou 503 JSON esperado com ela
   desligada), `migrate --check` e a rota de clientes; recria `celery-worker` e
   espera health `healthy`, `celery -A config inspect ping`/`registered`
   direcionados ao hostname do próprio container (`--destination
   celery@<hostname> --json`) respondendo pelo worker-alvo com `pong` e as
   tarefas de pagamento registradas; recria `celery-beat` e espera health
   `healthy`, pidfile vivo, linhas `PeriodicTask` presentes e configuradas
   (nome/tarefa/intervalo/habilitação/args/kwargs) e o snapshot da agenda
   efetivamente carregada pelo processo do beat em execução; só então recria o
   `web`, para o Nginx resolver o novo IP de `api`, e espera health + SPA.
8. **Gates pós-publicação**: imagem/label/health dos containers em execução
   (`api`, `web`, `celery-worker`, `celery-beat`), ping/tarefas registradas do
   worker-alvo, configuração e agenda efetiva do beat, migrations `clients`
   0001–0003, tabelas/constraints/triggers/funções, e HTTP pelo Nginx
   (`/api/clients/me/`, `/api/accounts/csrf/`, `/api/auth/browser/v1/config` e
   `/`). O estado só é gravado após todos passarem.

Task registrada no worker e tarefa realmente agendada no beat são verificadas
separadamente: o worker precisa responder pelo node-name do container em
execução (resposta de outro worker no broadcast é rejeitada), e o beat precisa
ter a linha `PeriodicTask` configurada e a agenda efetiva carregada pelo
`scheduler` em execução. O processo do beat grava um snapshot da agenda via
`config.beat_snapshot` no `beat_init` e a cada tick; a checagem exige que o
snapshot tenha `updated_at` válido, posterior ao início do processo do beat,
recente (falha fechada se ausente, inválido ou obsoleto) e identidade de
processo (`pid` + `process_start_ticks`) igual à do pidfile/processo vivo, além
de comparar as entradas com o scheduler em execução — não apenas com o banco.
No rollback, o probe executa dentro da imagem restaurada: se ela não tiver
`validate_beat_snapshot` (por exemplo `440d9dc`), o próprio probe valida o
snapshot v1 (scheduler, tarefas, PID/processo vivo, timestamp, recência e
`updated_at` posterior ao início do processo, o que rejeita PID reutilizado).
Se a imagem não fornecer evidência suficiente (sem `config/beat_snapshot`,
snapshot ausente/inválido/obsoleto, processo divergente ou `/proc` ilegível), a
readiness falha fechada e o rollback fica incompleto/não verificado — nunca
sucesso pela ausência do helper. O script não confia em
`inspect ping`/`registered` sem destino nem em linhas do banco ou no processo
vivo para proclamar o beat agendado. Uma tag/label correta da API não prova
readiness de worker ou beat.

Cada recriação de `api`, `web`, `celery-worker` ou `celery-beat` é registrada
como tentativa **antes** do `compose up`; se o comando falhar depois de trocar
o container, o estado real é inspecionado e o serviço entra no rollback. Se a
API foi recriada ou revertida e o `web` ainda não foi publicado (ou foi
revertido antes da API), o proxy é recriado com a imagem anterior do `web` e
verificado por `/api/clients/me/` pelo Nginx, mesmo que `web` não estivesse na
lista original de substituídos; `db`, `redis`, `minio` e `cloudflared` não são
recriados. Após qualquer rollback, as tags `:local` são realinhadas às imagens
efetivas dos containers primários.

Se a publicação falhar depois de substituir algum serviço, o release tenta
reverter **por serviço** os containers já recriados (ou afetados por um `up`
que falhou após trocar o container) para a tag de rollback anterior e registra
`services_attempted`, `services_replaced`, `services_rolled_back`,
`rollback_failed`, `rollback_warnings`, `proxy_refreshed`,
`proxy_refresh_error` e `service_states` (container/status/health/imagem real
de cada serviço) em `last-failure.json` e no resumo. Se algum serviço não
voltar à imagem anterior, o relatório é `partial` com o estado efetivo de cada
serviço; as tags `:local` são realinhadas às imagens efetivas. Migrations já
aplicadas não são revertidas por rollback de imagem; o relatório separa
`migration` de `image_rollback`. Serviços não substituídos (`db`, `redis`,
`minio`, `cloudflared`) não são recriados.

O projeto Compose é fixado com `--project-name amante_picanha`, o env-file é o
`~/amante_picanha/.env` existente e o compose vem do checkout exato. Volumes,
rede, portas e `db`/`minio`/`cloudflared` são preservados; nenhum projeto ou
volume novo é criado como efeito colateral.

**Janela de indisponibilidade**: recriar a API muda o IP do container, e o
`web` antigo mantém o upstream resolvido no start. Entre a recriação da API e a
do `web`, o site estático continua, mas `/api/` pode responder 502 por alguns
segundos. Não há promessa de zero downtime. O `cloudflared` não é recriado; se
o hostname público continuar em 502 depois de o `web` estar `healthy` e o teste
local do Nginx passar, reinicie apenas o `cloudflared` para renovar a resolução
de `web:80`.

### Artefatos e estado

- Backups: `~/backups/amante_picanha/<ambiente>-<sha12>-<UTC>-<run>.dump` e
  `.json` com bytes/SHA-256. Nunca vão para artifacts ou logs do GitHub.
- Estado: `~/.local/state/amante_picanha-deploy/state.json` (última revisão
  publicada), `previous-images-*.json` e `last-failure.json` (última falha,
  sem segredos).
- Tags de recuperação: `amante-picanha-api:rollback-<serviço>-*` e
  `amante-picanha-web:rollback-web-*`, além das tags imutáveis `:git-<SHA>`.
- O estado de sucesso registra `runtime_services` (`api`, `web`,
  `celery-worker`, `celery-beat`), as imagens/versões anteriores por serviço e
  as listas `worker_tasks`/`beat_tasks`; o beat grava em
  `/tmp/celerybeat-effective-schedule.json` (ou
  `CELERY_BEAT_SCHEDULE_SNAPSHOT_FILE`) apenas as entradas `payments.tasks.*`
  efetivamente carregadas.
- Nenhum segredo, dump ou dado pessoal é impresso. O script só lê
  `DJANGO_ALLOWED_HOSTS` do `.env` para escolher o `Host` do teste HTTP.

### Recuperação por etapa

Falha de build/preflight: nenhum serviço ou schema mudou; corrija a causa e
repita. Falha de backup: nenhuma migration rodou e o `web`/`api` antigos seguem;
o arquivo `.partial` fica com modo 600 para diagnóstico e não é um backup
válido. Falha de migration: a API antiga continua no ar e o frontend não foi
publicado; o schema pode ter migrations aplicadas até o ponto de falha. Não
execute migrations reversas, `--fake`, `drop`, `flush` ou restauração
automática: inspecione `showmigrations`/logs e pare para intervenção
autorizada.

Falha de readiness da API/worker/beat ou de gates depois da publicação: o
script tenta reverter automaticamente os serviços já substituídos/afetados
para as respectivas imagens anteriores, recria o `web` com a imagem anterior
para renovar o proxy quando a API mudou de container e verifica o proxy pelo
Nginx. O estado real por serviço fica em `last-failure.json`
(`service_states`, `services_image_restored`, `services_rolled_back`,
`rollback_failed`, `proxy_refresh_error`). `services_image_restored` separa a
imagem anterior restaurada de `services_rolled_back` (serviço pronto): o
worker-alvo só entra como pronto após `ping`/`registered`, e o beat após
pidfile, probe/snapshot fresco e agenda efetiva do processo anterior (inclusive
na imagem `440d9dc` com snapshot v1); se a readiness falhar após a imagem
voltar, `rollback_failed` registra o serviço e `image_rollback` fica
`partial`. Se o rollback automático não completar (por
exemplo, falha de compose/tag/readiness em um serviço), inspecione `docker
compose logs <serviço>` e o `last-failure.json`; use a tag `rollback-*`
específica do serviço com `docker tag <rollback> <repo>:local` + `up -d
--no-deps --force-recreate <serviço>`, e depois recrie/verifique o `web`. Isso
reverte a imagem, **não** o schema/migrations já aplicadas: `migration` e
`image_rollback` são reportados separadamente. Falha de publicação/proxy do
frontend: a API/worker/beat novos continuam até o rollback; inspecione `docker
compose logs web` e recrie o `web` com a imagem correta. Worker respondendo por
node errado, `PeriodicTask` ausente/desabilitada/fora do intervalo, agenda não
carregada ou snapshot ausente/inválido/obsoleto pelo beat em execução falham em
`worker-readiness`/`beat-readiness` antes do `web` e disparam o mesmo rollback.

A restauração de um dump só deve ser feita em banco isolado e com autorização;
o CD nunca restaura automaticamente. Preserve logs, backups e o estado antes de
qualquer intervenção.

### Administração do runner

```bash
systemctl --user status actions-runner     # estado
systemctl --user restart actions-runner    # reiniciar
journalctl --user -u actions-runner -f      # logs de serviço
tail -f ~/actions-runner/_diag/Runner__*.log  # logs do runner
```

Se o runner aparecer offline, confira o serviço. Para remover o runner:
`~/actions-runner/config.sh remove --token <TOKEN>` (token em Actions →
Runners) e `systemctl --user disable --now actions-runner`.

## Ambiente da API (Django + Postgres + MinIO)

O `api/` contém `accounts` (autenticação) e `clients` (perfil/endereço). Para
subir localmente:

```bash
cp deploy/.env.example .env   # se ainda não existir; ajuste as senhas
docker compose up -d --build db minio minio-init api
curl -I http://127.0.0.1:8001/admin/   # 302 = Django de pé, DB ok
```

- `db` — Postgres 17 com volume `pgdata`; o `api` roda `manage.py migrate`
  no boot, incluindo `clients` 0001–0003.
- `minio` — storage S3 de imagens/objetos (`pgsty/silo`, fork mantido da
  MinIO); console em `http://127.0.0.1:9001` (usuário/senha do `.env`).
- `minio-init` — one-shot, cria o bucket `S3_BUCKET`.
- `api` — servidor de desenvolvimento em `127.0.0.1:8001`. Com `S3_BUCKET` no
  `.env`, mídia vai para o MinIO; sem a variável, filesystem local (como no CI).

Superuser (sob demanda):

```bash
docker compose exec api python manage.py createsuperuser
```

A API ativa em produção é publicada pelo CD junto com o `web`; a flag
`ACCOUNTS_API_ENABLED` decide se as rotas privadas respondem 401/200 ou 503
JSON. O Nginx já encaminha `/api/`, `/admin/` e `/static/` para `api:8000`.

## Segurança e limites

- O `.env` contém token do tunnel e credenciais; nunca o commite. Deve ficar
  com permissão `600` e fora do contexto de build.
- O padrão `127.0.0.1:8081`/`127.0.0.1:8001` não expõe a aplicação na rede. Só
  o tunnel publica.
- A Cloudflare termina o TLS; não há certificado no host.
- O catálogo é público e ilustrativo; não coloque dados pessoais ou segredos
  no frontend.
- O Nginx encaminha `/api/` para `api:8000`; não publique a API ou o Nginx
  diretamente sem o tunnel/loopback.
- As imagens `node:24-alpine`, `nginx:stable-alpine` e
  `cloudflare/cloudflared:latest` podem ser fixadas em versões específicas se
  você quiser builds mais reprodutíveis.

## Painel administrativo e audiência

- `SITE_ENVIRONMENT`: use `sandbox` em desenvolvimento (selo visível “Dados de
  teste (sandbox)”) e `production` no servidor de produção. O valor é
  independente de `DEBUG`; em produção, somente pedidos pagos com tentativa de
  pagamento `approved` no ambiente `production` entram na receita. Pedidos sem
  origem comprovada aparecem no painel como pendentes de classificação.
- `AUDIENCE_TRACKING_ENABLED`: permanece `false` por padrão até a revisão de
  privacidade descrita em `docs/superpowers/specs/2026-12-27-admin-dashboard-design.md`.
  Ao ativar, defina `AUDIENCE_HMAC_SECRET` dedicado (ou aceite a derivação de
  `DJANGO_SECRET_KEY`), configure `AUDIENCE_TRUSTED_PROXY_COUNT` conforme o
  ingresso (ex.: `1` atrás do Nginx/Cloudflare Tunnel, para ler o IP real apenas
  do proxy confiável) e ajuste retenção/limites se necessário.
- A coleta não usa cookies nem identificador persistente: HMAC diário do IP,
  descartado em até 48 h; agregados diários retidos por até 180 dias. O
  histórico anterior à ativação fica zerado (sem backfill).
