# Deploy com Docker e Cloudflare Tunnel

Este diretório descreve como rodar a página React em Docker no `melgaserver` e
publicá-la por um Cloudflare Tunnel. O padrão usa dados mockados e não abre
porta pública no host.

## O que roda

- `web`: imagem estática (build Vite + Nginx), escutando na porta 80 do
  container e publicada em `127.0.0.1:8080` no host.
- `cloudflared`: opcional, no profile `tunnel`, conecta o hostname público do
  Cloudflare ao serviço `web:80` dentro da rede do Compose.
- O catálogo é demonstrativo (`VITE_USE_MOCKS=true`). Não há autenticação,
  checkout ou API DRF nesta versão.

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

O caminho pedido é `/home/amante_picanha`. Ele ainda não existe e o `sudo` pede
senha:

```bash
sudo mkdir -p /home/amante_picanha
sudo chown "$USER:$USER" /home/amante_picanha
cd /home/amante_picanha
```

Se não quiser usar `sudo`, use `~/amante_picanha` no lugar do caminho acima.

## Obter o código

Os arquivos Docker vivem na branch `docker-cloudflare` até este trabalho ser
mergeado. Use a branch que contém `Dockerfile` e `compose.yaml`: depois do
merge, `develop`; antes dele, `docker-cloudflare`.

**Via Git** — envie a branch que contém os arquivos e clone no servidor:

```bash
# no seu computador, na raiz do repositório
# depois do merge:
git push origin develop
# ou, antes do merge:
git push origin docker-cloudflare

# no servidor (use a mesma branch enviada)
git clone --branch develop https://github.com/gabriel-melgaco/amante_picanha.git /home/amante_picanha
# ou: git clone --branch docker-cloudflare ...
```

**Via rsync** — rode a partir do diretório que contém `Dockerfile` e
`compose.yaml` (a raiz da `develop` depois do merge, ou o worktree
`docker-cloudflare` antes dele):

```bash
rsync -az \
  --exclude .git \
  --exclude .worktrees \
  --exclude .superpowers \
  --exclude node_modules \
  --exclude web/dist \
  --exclude .env \
  --exclude 'web/.env*' \
  ./ melgaserver:/home/amante_picanha/
```

Rodar o `rsync` na raiz da `develop` antes do merge não leva os arquivos
Docker, porque eles estão no worktree e `.worktrees` é excluído. O `rsync` não
usa `--delete`; arquivos antigos podem ficar no servidor. O diretório remoto
precisa existir e ser gravável pelo usuário.

## Configurar o ambiente

Na raiz do projeto no servidor:

```bash
cp deploy/.env.example .env
chmod 600 .env
${EDITOR:-nano} .env
```

Valores:

- `VITE_USE_MOCKS=true`: mantém o catálogo demonstrativo.
- `VITE_API_URL=/api/produtos/`: só é usado quando os mocks são desligados.
- `WEB_BIND=127.0.0.1:8080`: porta do host; mantenha em localhost.
- `TUNNEL_TOKEN=`: preencha apenas para o tunnel nomeado.

As variáveis `VITE_*` são gravadas no build. Depois de alterá-las, rode
`docker compose up -d --build web`.

## Subir a aplicação

```bash
docker compose up -d --build --wait web
docker compose ps
curl -I http://127.0.0.1:8080
```

O `--wait` só retorna quando o healthcheck do `web` fica `healthy` (o intervalo
é de 30 s). O `cloudflared` não sobe sem o profile `tunnel`.

Para ver logs:

```bash
docker compose logs -f web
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
serviço local do tunnel é `web:80`; a porta `127.0.0.1:8080` do host não é
usada por esse container.

## Quick tunnel (demo temporária)

Sem conta, domínio ou token. Mantenha o `web` rodando e inicie o `cloudflared`
no host:

```bash
docker compose up -d --build web
docker run --rm --network host cloudflare/cloudflared:latest \
  tunnel --url http://127.0.0.1:8080
```

A URL `https://algo-aleatorio.trycloudflare.com` aparece no log. Ela muda a
cada execução, não tem SLA e serve só para demonstração. O processo precisa
ficar rodando; use `tmux`/`screen` ou um serviço se quiser mantê-lo.

## Atualizar o deploy

Com Git:

```bash
git pull --ff-only
docker compose up -d --build --wait
```

Com rsync, repita a cópia e depois:

```bash
docker compose up -d --build --wait
```

O `web` é recriado; o volume não guarda dados, então não há migração.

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
docker compose logs -f web
docker compose logs -f cloudflared
docker inspect --format '{{.State.Health.Status}}' "$(docker compose ps -q web)"
```

Problemas comuns:

- **Build não acha `assets/`**: rode o build na raiz do repositório, não em
  `web/`; o Dockerfile usa a raiz como contexto.
- **Porta em uso**: troque `WEB_BIND` no `.env`.
- **Tunnel 502**: o hostname público precisa apontar para `http://web:80` e o
  `web` precisa estar `healthy`.
- **Catálogo com erro**: se `VITE_USE_MOCKS=false`, não há API neste deploy;
  volte para `true` ou configure uma URL acessível.
- **Token inválido**: gere um novo token no tunnel e recrie o container.

## CI/CD (GitHub Actions)

Todo push para `develop` ou `main`, e todo PR, roda o CI no GitHub:
`npm ci`, testes (vitest), lint (oxlint) e build (Vite). No **push para
`develop`**, após o CI passar, o deploy roda sozinho no servidor.

O job de deploy executa em um **runner self-hosted** no `melgaserver`
(label `melgaserver`), instalado em `~/actions-runner` como serviço
systemd de usuário (`actions-runner.service`, sem sudo — requer
`Linger` habilitado). Ele faz exatamente o passo manual:

```bash
cd ~/amante_picanha && git pull && docker compose up -d --build
```

Segurança (repo público + self-hosted):

- PRs — inclusive de forks — só rodam em runners do GitHub, nunca no
  servidor. O job `deploy` exige `github.event_name == 'push'`, então
  só quem tem acesso de escrita dispara código no servidor.

Administração do runner:

```bash
systemctl --user status actions-runner     # estado
systemctl --user restart actions-runner    # reiniciar
journalctl --user -u actions-runner -f      # logs de serviço
tail -f ~/actions-runner/_diag/Runner__*.log  # logs do runner
```

Se o runner aparecer como offline no GitHub, confira o serviço. Para
remover o runner do repo: `~/actions-runner/config.sh remove --token
<TOKEN>` (token em Actions → Runners) e
`systemctl --user disable --now actions-runner`.

O deploy falha se a árvore do servidor estiver suja (`git pull`
recusa). Nesse caso, entre por SSH, resolva o arquivo e rode
`git pull` à mão uma vez; o pipeline volta a funcionar sozinho.

## Ambiente da API (Django + DRF + Postgres + MinIO)

O `api/` contém um projeto Django sem apps próprios (fase de ambiente).
Sobe com:

```bash
cp deploy/.env.example .env   # se ainda não existir; ajuste as senhas
docker compose up -d --build db minio minio-init api
curl -I http://127.0.0.1:8000/admin/   # 302 = Django de pé, DB ok
```

- `db` — Postgres 17 com volume `pgdata`; o `api` roda `manage.py migrate`
  no boot (hoje só as tabelas base do Django).
- `minio` — storage S3 de imagens/objetos (`pgsty/silo`, fork mantido da
  MinIO — as imagens oficiais saíram dos registros públicos em set/2026);
  console em `http://127.0.0.1:9001` (usuário/senha do `.env`).
- `minio-init` — one-shot, cria o bucket `S3_BUCKET`.
- `api` — dev server em `127.0.0.1:8000`. Storage: com `S3_BUCKET` no
  `.env`, mídia vai pro MinIO via django-storages; sem a var, filesystem
  local (é assim que o CI roda, sem MinIO).

Superuser (sob demanda):

```bash
docker compose exec api python manage.py createsuperuser
```

O deploy automático (CI/CD) continua subindo **apenas o `web`** no
melgaserver; o stack da API vai pra produção quando surgir o primeiro
endpoint. O CI valida o `api` em todo push com Postgres service
container (`manage.py check` + `migrate`). Nota: o nginx já faz proxy de
`/api/` para `api:8000`; enquanto o serviço `api` não existir no
servidor, chamadas a `/api/` retornam 502 — o site segue nos mocks
(`VITE_USE_MOCKS=true`), sem impacto.

## Segurança e limites

- O `.env` contém o token do tunnel; nunca o commite. O arquivo é ignorado pelo
  Git e deve ficar com permissão `600`.
- O padrão `127.0.0.1:8080` não expõe a aplicação na rede. Só o tunnel publica.
- A Cloudflare termina o TLS; não há certificado no host.
- A página é pública, sem login e com preços ilustrativos. Não coloque dados
  pessoais ou segredos no frontend.
- O build atual não tem proxy `/api` no Nginx. Quando o DRF existir, use uma
  `VITE_API_URL` absoluta com CORS ou adicione um proxy em uma mudança
  separada.
- As imagens `node:24-alpine`, `nginx:stable-alpine` e
  `cloudflare/cloudflared:latest` podem ser fixadas em versões específicas se
  você quiser builds mais reprodutíveis.
