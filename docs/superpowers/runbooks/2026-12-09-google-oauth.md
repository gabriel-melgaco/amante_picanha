# Google OAuth — operação local e checklist de ativação

Data: 2026-12-09
Estado: código local revisável; nenhum recurso foi criado no Google Cloud,
nenhuma credencial real foi configurada e o fluxo está fechado por default.

## Duas URLs diferentes

| URL | Método | Papel |
|---|---|---|
| `/api/auth/browser/v1/auth/provider/redirect` | POST form | Início same-origin; recebe `provider=google`, `process=login|connect`, `callback_url` e `csrfmiddlewaretoken`; responde 302 ao Google. |
| `GOOGLE_OAUTH_CALLBACK_URL` (path exato `/api/auth/google/callback/`) | GET | Callback Google -> backend; recebe `code`/`state`, valida state/PKCE, troca o code e cria a sessão/link. Esta é a URI cadastrada no Google Cloud. |
| `/account/google/return/login` | GET | Retorno backend -> React após login. Sem token; a página consulta `me`. |
| `/account/google/return/connect` | GET | Retorno backend -> React após vinculação. A página consulta `/api/accounts/google/` antes de afirmar vínculo. |

O `callback_url` aceito é somente um desses dois caminhos de conta, relativo
ou absoluto na origem `ACCOUNTS_FRONTEND_BASE_URL`. `next`/`returnTo`
arbitrários não são aceitos.

Exemplo de submissão (sem credenciais; o token vem de
`GET /api/accounts/csrf/`):

```html
<form method="post" action="/api/auth/browser/v1/auth/provider/redirect">
  <input type="hidden" name="provider" value="google">
  <input type="hidden" name="process" value="login">
  <input type="hidden" name="callback_url" value="/account/google/return/login">
  <input type="hidden" name="csrfmiddlewaretoken" value="TOKEN_CSRF">
  <button type="submit">Continuar com Google</button>
</form>
```

## Variáveis (somente servidor)

```dotenv
GOOGLE_OAUTH_ENABLED=false
GOOGLE_OAUTH_CLIENT_ID=
GOOGLE_OAUTH_CLIENT_SECRET=
GOOGLE_OAUTH_CALLBACK_URL=http://localhost:8000/api/auth/google/callback/
```

- `GOOGLE_OAUTH_ENABLED` é independente de `ACCOUNTS_API_ENABLED`; o fluxo só
  opera com ambos `true` e configuração válida.
- O segredo nunca vai para `VITE_*`, React, fixtures ou logs.
- Em produção use HTTPS e o domínio real. HTTP só é aceito para
  `localhost`/`127.0.0.1` com `DEBUG=True`.
- Não criar `SocialApp` no banco em paralelo: a fonte é
  `SOCIALACCOUNT_PROVIDERS["google"]["APP"]`.

## HTTPS público atrás do proxy

Caminho: navegador HTTPS -> Cloudflare Tunnel -> nginx HTTP interno -> Django.
O nginx repassa `X-Forwarded-Proto: https` somente quando o ingresso já veio
como `https`; ausente, `http` ou valor inesperado usa o esquema da conexão
interna. O Django continua recebendo HTTP no socket e só reconhece o esquema
público com `DJANGO_TRUST_PROXY_SSL_HEADER=true`, que configura
`SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https")`. Sem isso, um
POST de mesma origem HTTPS com token CSRF válido é rejeitado (403).

Habilite apenas quando o ingresso confiável controlar/sobrescrever o header e
nginx/API não estiverem expostos diretamente a clientes não confiáveis. No
`compose.yaml`, `web` e `api` são publicados em `127.0.0.1` por default;
mantenha esses binds. Normalizar o header não autentica a origem dele.

```dotenv
DJANGO_TRUST_PROXY_SSL_HEADER=false
```

Mudar `.env`, nginx ou compose em produção é execução operacional separada;
nada disso foi aplicado no servidor por este runbook.

## Checklist manual do Google Cloud (não executado)

1. Criar um cliente OAuth do tipo **Web application** no projeto correto.
2. Cadastrar a **Authorized redirect URI** exatamente igual a
   `GOOGLE_OAUTH_CALLBACK_URL` (esquema, host, porta, path e barra final).
3. Configurar a consent screen; em modo de teste, adicionar as contas de teste
   autorizadas. Publicar somente após revisão de marca/privacidade.
4. Habilitar escopos `openid`, `profile`, `email`; não solicitar Drive, Gmail,
   offline access ou refresh token.
5. Copiar client id/secret apenas para o ambiente servidor.
6. Ligar `ACCOUNTS_API_ENABLED=true` e `GOOGLE_OAUTH_ENABLED=true` juntos;
   rodar `python manage.py check` e confirmar que não há `accounts.E006..E008`.
7. Testar consentimento real, cancelamento, conta nova, login recorrente e
   colisão com conta local. Nenhum desses passos foi executado nesta entrega.

## O que a biblioteca valida nesta versão (65.23.1)

- Fluxo authorization code com `state` single-use na sessão (TTL 600 s) e PKCE
  S256; o callback legítimo é GET, o início é POST com CSRF.
- `GoogleOAuth2Adapter` customizado usa sempre a URL de callback configurada
  no servidor, não `Host`/`X-Forwarded-*`, e valida a assinatura RS256 do
  `id_token` com os certificados Google além de `iss`, `aud` e `exp` via PyJWT.
- Não há `nonce` neste provider/versão; a proteção CSRF é o `state` vinculado
  ao navegador. Não foi escrito verificador JWT próprio.
- Nenhum access/refresh token é persistido (`SOCIALACCOUNT_STORE_TOKENS=False`).

## Rollback e limites

- Desligar `GOOGLE_OAUTH_ENABLED` fecha início, callback, token, signup social
  e gestão de providers; callbacks pendentes são bloqueados antes de criar
  conta/vínculo/sessão.
- Não há desvinculação, troca de identidade, múltiplos provedores ou fusão de
  contas nesta fase.
- Sem teste real no Google, sem DNS/consent screen, sem deploy e sem migração
  do banco ativo. O ensaio de migrations usa PostgreSQL isolado.
- Rate limits continuam por processo até a fase operacional de cache
  compartilhado.
