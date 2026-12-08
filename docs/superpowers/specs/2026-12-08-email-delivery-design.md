# Fase 3 — entrega de e-mail, confirmação e recuperação de senha

Data: 2026-12-08
Status: implementado e testado em isolamento; **não ativado** no servidor.
`ACCOUNTS_API_ENABLED` permanece `false` e o banco ativo não foi tocado.

## Intenção

Fechar a lacuna operacional da Fase 2: o allauth headless já cria contas,
exige confirmação e monta recuperação de senha, mas o projeto ainda não tem
transporte real, templates em português nem cobertura dos fluxos completos.
Esta fase entrega esses três itens **localmente**, mantendo
`ACCOUNTS_API_ENABLED=false` e sem tocar no banco/containers ativos.

O objetivo não é “login pronto”. É permitir que a futura tela React consiga
confirmar e-mail e redefinir senha por endpoints nativos já existentes, com
links que apontam para páginas futuras do frontend, e com um caminho de
ativação operacional explícito para o Resend.

## Fora de escopo

- React, páginas visuais, Google/social, MFA, clients, checkout, admin CRUD,
  `create_admin`, webhooks, bounce/complaint, supressão e fila durável.
- Ativar `ACCOUNTS_API_ENABLED`, enviar e-mail real, criar DNS/domínio/chave
  Resend, fazer deploy, restart, migração ativa, commit ou push.
- Trocar a verificação por link por códigos. A Fase 2 fixou links; a Fase 3
  preserva esse contrato.
- JWT, token de app, CORS permissivo, `csrf_exempt` ou segredo no navegador.

## Abordagens consideradas

1. **django-anymail 15.3 com backend Resend + backend dummy por padrão.**
   Usa o mecanismo `django.core.mail` que o allauth já chama, tem backend
   Resend mantido, timeout configurável e testes de HTTP mockado. Escolhida:
   menos código próprio e nenhuma alteração nas views do allauth.
2. **Backend Resend próprio com `requests`.** Daria controle total de
   idempotência e headers, mas duplicaria tratamento de erro, timeout,
   MIME e resposta do provedor. Rejeitada nesta fase.
3. **Verificação por código (`EMAIL_VERIFICATION_BY_CODE_ENABLED=True`)**
   para usar `POST /auth/email/verify/resend`. Rejeitada: mudaria o contrato
   da Fase 2, exigiria UI de código e quebraria os links
   `/account/verify-email/{key}` já definidos. O reenvio por link será feito
   pelos caminhos nativos existentes e documentado.

Não haverá fila, Celery, Redis ou retry automático. O envio é síncrono e
limitado; uma resposta `queued` do Resend significa aceite do provedor, não
entrega na caixa postal.

## Transporte

- Dependência fixada: `django-anymail==15.3` (suporta Django 5.2; backend
  Resend desde a 10.2). Sem `[resend]`: não usamos webhooks nem `svix`.
- `EMAIL_BACKEND` default:
  `django.core.mail.backends.dummy.EmailBackend`. Nunca SMTP localhost,
  console ou arquivo por fallback.
- Backend real: `anymail.backends.resend.EmailBackend`.
- `DEFAULT_FROM_EMAIL` e `RESEND_REPLY_TO` validados no carregamento
  (endereço válido, sem CR/LF, sem injeção de header). O remetente precisa
  ser um domínio verificado no Resend; isso é verificado no checklist
  operacional, não pelo código.
- `RESEND_API_KEY` só no servidor, lido de ambiente. Não vai para Vite,
  fixtures, logs, HTML ou respostas.
- `ANYMAIL = {"RESEND_API_KEY": ..., "REQUESTS_TIMEOUT": 10}` e, se
  configurado, `SEND_DEFAULTS={"reply_to": [...]}`. O timeout é explícito
  para o transporte HTTP.
- Sem retry automático em 429/5xx/timeout/connection error. Não há nova
  geração de token em retry porque não existe retry. Se uma repetição for
  adicionada depois, usar `Idempotency-Key` do Resend (janela de 24 h) com
  chave técnica estável e sem PII; isso exigiria um backend próprio ou
  extensão do backend, portanto fica documentado como pendência, não
  implementado agora.
- `fail_silently=False` no fluxo do allauth: falha de transporte aparece
  como erro seguro (500 nativo, sem detalhes), deixa o usuário pendente e
  permite nova tentativa explícita. O backend aceita `fail_silently=True`
  (comportamento do Anymail), mas o projeto não o usa para esconder falhas.

### Prontidão

Um system check (`accounts.checks`) falha quando `ACCOUNTS_API_ENABLED=True`
e:

- o backend não é o Resend (`E001`);
- falta `RESEND_API_KEY` (`E002`);
- `DEFAULT_FROM_EMAIL`/reply-to não são válidos (`E003`);
- em `DEBUG=False`, `ACCOUNTS_FRONTEND_BASE_URL` não é HTTPS (`E004`);
- `DEBUG=True` (`E005`).

Com o gate fechado (estado atual), o check não bloqueia o desenvolvimento.
As mensagens citam o nome da variável, nunca o valor ou a chave. O
`healthcheck` do compose já roda `manage.py check`, então uma ativação
incompleta falha cedo.

### Base de links

`ACCOUNTS_FRONTEND_BASE_URL` é validada na importação como URL absoluta
`http`/`https`, sem credenciais, query ou fragmento. HTTPS é exigido pelo
check de prontidão quando `ACCOUNTS_API_ENABLED=True` e `DEBUG=False`; assim
o app ainda sobe fechado com uma configuração temporária. `HEADLESS_FRONTEND_URLS`
continua sendo a única fonte dos links; `Host`, `Origin`, `next` e
`X-Forwarded-*` do cliente não trocam o domínio. Os templates não usam
`current_site.domain` (portanto não dependem do `example.com` do
`django_site`).

## Templates

Em `api/accounts/templates/account/email/`, sobrepondo os templates do
allauth pela ordem de `INSTALLED_APPS` (`accounts` antes de `allauth`):

- confirmação de cadastro (assunto, texto e HTML);
- confirmação reenviada por login (assunto, texto e HTML);
- recuperação de senha (assunto, texto e HTML);
- “conta já existe”, usado na anti-enumeração de cadastro;
- “conta desconhecida”, usado quando a recuperação é pedida para e-mail sem
  conta.

Cada mensagem tem texto simples e HTML equivalente, assunto curto com
`[Amante Picanha]`, ação clara, validade efetiva (3 dias para confirmação,
1 hora para reset) e instrução para ignorar se não foi solicitada. Nenhum
template inclui senha, flags administrativas, dados comerciais ou token em
texto fora do link. Valores interpolados são escapados pelo template
(HTML); os endereços e o assunto são validados no settings.

O assunto não usa `django_site.name`. O prefixo é
`ACCOUNT_EMAIL_SUBJECT_PREFIX="[Amante Picanha] "`.

## Expiração e sessão

- `ACCOUNT_EMAIL_CONFIRMATION_EXPIRE_DAYS=3`.
- `PASSWORD_RESET_TIMEOUT=3600` (1 hora).
- `ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION=False`: confirmar não autentica,
  mesmo no navegador que iniciou o cadastro.
- `ACCOUNT_LOGIN_ON_PASSWORD_RESET=False`: redefinir não autentica.
- `ACCOUNT_EMAIL_NOTIFICATIONS=False`: sem e-mails de notificação extra.
- Após reset, o hash de autenticação do Django invalida as sessões
  anteriores; a sessão que fez o reset também não fica autenticada. O
  usuário precisa fazer login de novo.
- A recuperação não altera `is_active`, `is_staff`, `is_superuser` nem o
  e-mail. Ela não marca `EmailAddress.verified`.

## Contratos nativos exercitados

Prefixo `/api/auth/browser/v1`. Todos os POST exigem CSRF; o cliente de
teste usa `enforce_csrf_checks=True`.

### Confirmação

- `POST /auth/signup`: 401 pendente; cria usuário comum e `EmailAddress`
  não verificada; envia a mensagem.
- `GET /auth/email/verify` com header `X-Email-Verification-Key`: 200 com
  dados da `EmailAddress`/usuário; **não** altera estado.
- `POST /auth/email/verify` com `{"key": "..."}`: confirma; retorna 401
  nativo (continua anônimo), com `meta.is_authenticated=false`. Não é 200.
- `POST /auth/email/verify/resend`: 409 em modo link (só existe para
  verificação por código).
- Reenvio por link: nova tentativa de login com senha correta dispara o
  e-mail; `confirm_email` limita a 1/60 s por e-mail e ignora o envio extra
  silenciosamente. `PUT /account/email` também reenvia para usuário
  autenticado, mas não serve para conta pendente sem sessão.
- Chave inválida/expirada: 400 nativo (`invalid_or_expired_key`). Chave é
  HMAC ligada à `EmailAddress`; confirma somente o endereço original.
- Reapresentação depois de confirmada: 400, sem segundo efeito, porque a
  chave HMAC não resolve mais uma `EmailAddress` verificada.
- Confirmação em outro navegador funciona sem a sessão pendente; não
  autentica. Login posterior é obrigatório.
- Duplicar cadastro de e-mail existente envia “conta já existe” e mantém a
  resposta pending, sem criar usuário e sem revelar existência.

### Recuperação

- `POST /auth/password/request` com `{"email": "..."}`: 200 genérico para
  e-mail conhecido/desconhecido/inativo; envia recuperação ou “conta
  desconhecida”, sem revelar qual.
- `GET /auth/password/reset` com header `X-Password-Reset-Key`: 200 com
  dados do usuário; não altera senha nem autentica.
- `POST /auth/password/reset` com `{"key": "...", "password": "..."}`:
  valida a chave, aplica os validadores Django, redefine; retorna 401 nativo
  (anônimo), sem login automático.
- Chave inválida/expirada, senha fraca e reutilização: 400 nativo, sem
  alteração.
- Senha antiga deixa de funcionar; a nova funciona. Sessões anteriores
  ficam inválidas pelo hash de autenticação do Django. Conta inativa
  continua inativa; conta não verificada continua não verificada.
- Solicitar recuperação não confirma o e-mail e não revela a existência da
  conta na resposta HTTP.

## Testes

Além dos 63 testes existentes, acrescentar:

- mailbox locmem provando texto/HTML, assunto, identidade, validade,
  domínio, escaping e ausência de token em respostas;
- fluxo completo signup → e-mail → GET sem mutação → POST com CSRF →
  `EmailAddress.verified` → login/`me`; outro navegador; reenvio limitado;
  chave inválida/expirada/reapresentada; destinatário errado;
- reset: request genérico, GET sem mutação, senha fraca, chave inválida e
  expirada, sucesso sem login, senha antiga recusada, reutilização, sessão
  anterior revogada, flags/e-mail/verificação preservados, conta inativa;
- transporte com HTTP mockado: sucesso `queued`, 401/403/429/5xx, timeout,
  connection error, uma única tentativa, timeout 10 s, `fail_silently`,
  ausência da chave em exceções/respostas;
- configuração: backend dummy default, gate fechado, check de prontidão,
  URL hostil, header de domínio falso, remetente inválido, nenhuma chamada
  externa;
- CSRF ausente/inválido nos endpoints de confirmação/reset e gate 503
  continua cobrindo as rotas.

Testes de relógio usam mock de `django.core.signing.time.time` e de
`PasswordResetTokenGenerator._now`, sem `sleep`. O banco de testes é
PostgreSQL exclusivo; nenhum teste toca o banco ativo.

## Ativação futura (não executar agora)

1. Transição do banco ativo pelo runbook da Fase 1/2; nunca subir a API nova
   antes dela.
2. Domínio e remetente verificados no Resend, DNS do provedor aplicado,
   chave de envio server-side, `DEFAULT_FROM_EMAIL` e reply-to definidos.
3. `EMAIL_BACKEND=anymail.backends.resend.EmailBackend`,
   `ACCOUNTS_FRONTEND_BASE_URL` HTTPS, `DEBUG=False`, cache compartilhado
   para rate limits, proxy/HTTPS revisados, frontend com as páginas de
   confirmação/reset publicadas.
4. `python manage.py check` verde; teste autorizado de recebimento (não
   apenas aceite da API); só então `ACCOUNTS_API_ENABLED=true`.
5. Bounce/complaint/supressão/fila durável/observabilidade continuam fora
   desta fase e não podem ser declarados homologados.

## Evidência do ensaio local (2026-12-08)

- Suíte completa `manage.py test accounts --keepdb --noinput -v 2`:
  **108 testes, OK**, exit 0 (63 da Fase 2 + 45 novos).
- `manage.py check`, `makemigrations --check --dry-run` e `migrate --plan`
  no banco de teste migrado: exit 0, sem alterações/migrations planejadas.
- `rehearse_migrations.py` continua passando os cenários de instalação nova,
  transição legado e recusa segura.
- Testes de transporte usam `requests.Session.request` mockado; nenhuma
  chamada externa. As chaves e senhas não aparecem nas exceções/respostas
  testadas.
- O banco ativo permaneceu com 18 migrations, 0 usuários e sem tabelas do
  allauth; a API ativa não foi reiniciada. Nenhum e-mail real foi enviado.

## Riscos e limites conhecidos

- Envio síncrono no processo web: latência e indisponibilidade do Resend
  afetam signup/login/reset. Sem fila durável, sem retry e sem garantia de
  entrega.
- Rate limit LocMem é por processo; não é limite global multiworker.
- Endpoints nativos de confirmação/reset retornam 401 no sucesso porque não
  autenticam; o frontend precisa tratar isso como sucesso funcional, não
  como “sessão criada”.
- Sem UI, as páginas de link ainda não existem; a entrega é contrato de API
  e e-mail, não fluxo visual. A chave de confirmação chega percent-encoded no
  caminho e precisa ser decodificada antes do POST.
- O domínio/remetente Resend e o teste real de recebimento são pendências
  operacionais bloqueadas por credenciais; não serão simulados como
  homologados.
