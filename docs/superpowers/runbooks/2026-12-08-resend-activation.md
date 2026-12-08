# Runbook: ativação do Resend e dos fluxos de confirmação/reset

Data: 2026-12-08
Status: checklist futuro. **Nada deste runbook foi executado no servidor.**
A Fase 3 está implementada e testada localmente; o gate e a env ativa
continuam fechados.

## Pré-condições

- Transição do banco ativo concluída pelo
  `docs/superpowers/runbooks/2026-12-08-accounts-user-transition.md`.
- Frontend com as páginas `/account/verify-email/{key}` e
  `/account/password/reset/key/{key}` publicado no mesmo domínio da API.
- HTTPS e fronteira de proxy/Cloudflare revisados; `DEBUG=False`.
- Cache compartilhado para rate limits (LocMem não é limite global
  multiworker).
- Autorização separada para criar DNS/credencial, enviar e-mail real,
  reconstruir/reiniciar a API ou alterar a env ativa.

## Checklist do Resend

- [ ] Domínio de envio verificado no painel do Resend.
- [ ] Registros DNS exigidos pelo provedor aplicados e propagados.
- [ ] Remetente verificado, por exemplo
  `Amante Picanha <no-reply@dominio-verificado>`.
- [ ] Chave de API com permissão somente de envio; guardada no ambiente
  server-side, nunca no Vite/React, git, fixtures ou logs.
- [ ] `RESEND_REPLY_TO` opcional definido com endereço verificado.
- [ ] Nenhum webhook, bounce/complaint, supressão ou fila será declarado
  homologado nesta fase.
- [ ] Teste de recebimento real autorizado, para uma caixa controlada,
  separado do simples aceite `queued` da API.

## Variáveis

```dotenv
EMAIL_BACKEND=anymail.backends.resend.EmailBackend
DEFAULT_FROM_EMAIL=Amante Picanha <no-reply@dominio-verificado>
RESEND_API_KEY=<chave-de-envio-server-side>
RESEND_REPLY_TO=<opcional-verificado>
ACCOUNTS_FRONTEND_BASE_URL=https://app.dominio-verificado
DJANGO_DEBUG=false
ACCOUNTS_API_ENABLED=false
```

`EMAIL_BACKEND=django.core.mail.backends.dummy.EmailBackend` é o default
seguro. Não usar SMTP localhost, console ou arquivo como fallback de
produção. Não colocar nenhuma dessas variáveis no build do Vite.

## Verificação antes de abrir o gate

A imagem precisa ter sido reconstruída com
`django-anymail==15.3`. Não iniciar o container normal: o `entrypoint.sh`
executa `migrate --noinput` automaticamente. Usar `--entrypoint python` para
rodar apenas o check:

```bash
docker compose run --rm --no-deps --entrypoint python api \
  manage.py check
```

Com `ACCOUNTS_API_ENABLED=false`, o check deve passar sem exigir Resend. Para
validar a prontidão, rodar o check com `ACCOUNTS_API_ENABLED=true` apenas
como variável do comando (sem alterar o `.env` ativo) e confirmar que não há
`accounts.E001`, `E002`, `E003`, `E004` ou `E005`:

```bash
docker compose run --rm --no-deps \
  -e ACCOUNTS_API_ENABLED=true --entrypoint python api \
  manage.py check
```

Os checks só citam nomes de variáveis; nunca imprimem a chave ou o valor do
remetente.

## Ativação

1. Fazer backup verificado do banco e confirmar a restauração.
2. Confirmar transição aplicada e `migrate --plan` sem operações pendentes.
3. Publicar o frontend das páginas de link.
4. Configurar as variáveis server-side e rodar o check acima.
5. Enviar um e-mail real autorizado para uma caixa controlada; confirmar
   recebimento, remetente, link e pasta de spam. Guardar o ID do Resend.
6. Só então definir `ACCOUNTS_API_ENABLED=true` e reconstruir/reiniciar a API
   com autorização separada. O gate é lido no processo; não há hot reload.
7. Repetir signup, confirmação, login, reset e login com senha nova em um
   navegador real. Lembrar: confirmação/reset de sucesso retornam 401
   anônimo, não 200; a página deve decodificar a chave do caminho.

## Redação de logs e URLs sensíveis

O link de confirmação/reset é uma credencial bearer no caminho da página
React (`/account/verify-email/{key}` e
`/account/password/reset/key/{key}`). Antes de publicar:

- Configurar nginx/proxy para não gravar o path completo dessas rotas no
  access log; usar um `map` que substitua o segmento da chave por
  `[redacted]` ou desabilitar o log dessas rotas.
- Revisar Cloudflare Logpush/analytics e qualquer APM para excluir ou redigir
  esses paths.
- Não carregar analytics/pixels na página sensível; usar `Referrer-Policy`
  restritiva e remover a chave da URL após o processamento.
- Não registrar a chave em mensagens de erro, traces, filas ou ferramentas de
  diagnóstico. O header `X-Email-Verification-Key`/`X-Password-Reset-Key` e o
  corpo do POST também não devem ser logados.

## Rollback

- Definir `ACCOUNTS_API_ENABLED=false` e reiniciar a API com autorização.
- Não apagar tabelas, usuários, sessões, migrations ou volumes.
- Se o transporte falhar, o usuário fica pendente e pode tentar de novo; não
  marcar e-mail como verificado manualmente.
- Não editar `django_migrations` nem usar `--fake`.

## Fora desta fase

- Bounce, complaint, supressão, reputação e entrega na caixa postal.
- Fila durável, Celery/Redis, retry automático e idempotência automática.
- Observabilidade de envio, alertas e dashboards.
- Google/social, MFA, app/JWT, painel administrativo e CRUD.
- Garantia de que o aceite `queued` do provedor virou entrega.
