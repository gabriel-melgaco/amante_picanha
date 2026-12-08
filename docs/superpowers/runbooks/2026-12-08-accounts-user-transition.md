# Runbook: transição de `auth.User` para `accounts.User`

Data: 2026-12-08
Fase: 1 (fundação) + integração da Fase 2 (allauth headless, API fechada)
Status: ensaiado em PostgreSQL isolado. **Não aplicado no banco ativo.**

## Por que este procedimento existe

O banco histórico já tem as migrations padrão aplicadas, incluindo
`admin.0001_initial`. Essa migration tem uma dependência "swappable" do modelo
de usuário. Se `AUTH_USER_MODEL` virar `accounts.User` e `accounts.0001` ainda
não estiver registrada, qualquer `migrate` falha com
`InconsistentMigrationHistory` antes de tocar no schema:

```
Migration admin.0001_initial is applied before its dependency
accounts.0001_initial on database 'default'.
```

Além disso, `django_admin_log.user_id` é uma FK física para `auth_user`, e as
tabelas M2M `auth_user_groups` / `auth_user_user_permissions` também apontam
para lá. Trocar só a configuração não move essas constraints.

A solução ensaiada é aplicar `accounts.0001` **enquanto** o settings ainda
aponta para `auth.User`, mas com o app `accounts` instalado. A migration:

1. valida todas as pré-condições antes do primeiro DDL;
2. renomeia `auth_user` para `accounts_user` e as duas tabelas M2M em lugar;
3. remove `username` (a tabela legada está vazia);
4. alinha `id`/`user_id` para `bigint` e cria as constraints de e-mail;
5. registra `accounts.0001` sem `--fake` e sem editar `django_migrations`.

O `admin.0001` já aplicado passa a ter sua dependência satisfeita. A FK física
de `django_admin_log` acompanha o rename da tabela. Depois o settings final
(`accounts.User`) roda `migrate` sem inconsistência.

## Pré-condições obrigatórias

Abortar sem DDL se qualquer item falhar. Não apagar tabelas, não usar
`migrate --fake`, não editar `django_migrations` manualmente.

- Backup verificado do banco e teste de restauração.
- Janela de manutenção; `web`/`api` parados e o serviço `db` saudável. O
  `api/entrypoint.sh` executa `migrate --noinput` automaticamente: **não
  iniciar o container da API** antes do passo 4.
- PostgreSQL 17 (o ensaio usou 17.11).
- Histórico observado, sem migrations do app `accounts`:

```sql
select app, count(*) from django_migrations
where app in ('admin','auth','contenttypes','sessions')
group by app order by app;
-- admin 3, auth 12, contenttypes 2, sessions 1
```

- Nenhum usuário, staff ou log de admin:

```sql
select
  (select count(*) from auth_user) as users,
  (select count(*) from auth_user where is_staff) as staff,
  (select count(*) from django_admin_log) as admin_logs;
-- 0, 0, 0
```

- Nenhuma tabela `accounts_user*` existe.
- As únicas FKs que referenciam `auth_user` são as duas M2M e
  `django_admin_log.user_id`:

```sql
select conrelid::regclass::text as referencing_table,
       conname,
       pg_get_constraintdef(oid) as definition
from pg_constraint
where contype = 'f' and confrelid = 'auth_user'::regclass
order by 1;
```

Se aparecer qualquer outra tabela, ou qualquer linha em `auth_user`, **parar**.
O procedimento não inventa identidade nem descarta dados. Usuários existentes
exigem uma migration de cópia/mapeamento revisada e autorizada.

## Procedimento

### 1. Backup e parada

Fazer o backup, validar a restauração e parar `api`/`web` sem iniciar a stack
ativa de novo até o passo 6.

### 2. Deploy do código desta fase

O settings final já contém:

```python
AUTH_USER_MODEL = 'accounts.User'
```

e `accounts` está em `INSTALLED_APPS`. Não iniciar o container da API ainda.

### 3. Aplicar `accounts.0001` com o settings temporário legado

Este é o único passo que usa `auth.User`. O app `accounts` continua instalado
para que a migration exista:

```bash
docker compose run --rm --no-deps -e ACCOUNTS_LEGACY_TRANSITION=1 \
  --entrypoint python api \
  manage.py migrate accounts --noinput -v 2 \
  --settings=accounts.tests.legacy_transition_settings
```

O flag `ACCOUNTS_LEGACY_TRANSITION=1` é exigido pelo módulo de settings de
transição; ele não é um seletor permanente de produção.

Resultado esperado: `Applying accounts.0001_initial... OK`.

Por que não usar o settings final aqui? Porque `admin.0001` já está aplicado e
sua dependência seria `accounts.0001`, ainda não registrada. O settings legado
mantém essa dependência em `auth.User`; depois o rename e o registro acontecem
juntos, na mesma transação.

O módulo `accounts.tests.legacy_transition_settings` é **somente para esta
transição**. Nunca servir tráfego com ele.

### 4. Rodar o migrate final

```bash
docker compose run --rm --no-deps --entrypoint python api \
  manage.py migrate --noinput -v 2
```

Esperado: aplicação de `account.0001..0009` e `sites.0001..0002` (as migrations
da Fase 2), além de `accounts.0001` já registrada. Não pode haver
`InconsistentMigrationHistory`. Uma segunda execução de `migrate` deve ser
no-op; o settings final agora está coerente com o schema adotado.

### 5. Verificar antes de subir a aplicação

```sql
-- tabelas renomeadas; auth_user não existe mais
select tablename from pg_tables
where schemaname = 'public' and tablename like '%user%'
order by 1;

-- a FK de log aponta para accounts_user
select conname, pg_get_constraintdef(oid)
from pg_constraint
where conrelid = 'django_admin_log'::regclass and contype = 'f'
  and pg_get_constraintdef(oid) like 'FOREIGN KEY (user_id)%';

-- e-mail único e único por caixa
select conname, pg_get_constraintdef(oid)
from pg_constraint
where conrelid = 'accounts_user'::regclass;

select indexname, indexdef
from pg_indexes
where tablename = 'accounts_user'
order by indexname;

-- tipos alinhados com o modelo novo
select table_name, column_name, data_type
from information_schema.columns
where (table_name = 'accounts_user' and column_name = 'id')
   or (table_name in ('accounts_user_groups',
                      'accounts_user_user_permissions',
                      'django_admin_log')
       and column_name = 'user_id')
order by table_name;

-- histórico preservado, accounts.0001 e allauth/sites aplicados
select app, name from django_migrations
where app in ('accounts','admin','account','sites') order by app, id;

-- allauth e sites instalados, com FK de e-mail para o usuário novo
select tablename from pg_tables
where schemaname = 'public' and tablename in ('account_emailaddress','django_site');

select conname, pg_get_constraintdef(oid)
from pg_constraint
where conrelid = 'account_emailaddress'::regclass and contype = 'f';
```

Também rodar, no ambiente da API:

```bash
docker compose run --rm --no-deps --entrypoint python api manage.py check
docker compose run --rm --no-deps --entrypoint python api \
  manage.py makemigrations --check --dry-run
docker compose run --rm --no-deps --entrypoint python api \
  manage.py migrate --plan
```

### 6. Subir a aplicação

Só agora iniciar `api`/`web`. O `entrypoint.sh` roda `migrate` outra vez; deve
ser um no-op. A API de autenticação permanece fechada
(`ACCOUNTS_API_ENABLED=false`) até o checklist da Fase 3; as rotas
`/api/auth/` e `/api/accounts/` respondem 503 e nenhuma tela de login é
entregue nesta ativação. A Fase 3 entrega o transporte Resend e os fluxos de
confirmação/reset localmente, mas a ativação pública continua separada.

## Segunda execução e idempotência

Se `accounts.0001` já estiver registrada e o schema final estiver presente, o
procedimento é um no-op. Não executar `--fake`. Os comandos `migrate` devem
responder `No migrations to apply.`; `migrate --plan` deve responder
`No planned migration operations.`.

O ensaio automatizado executa o passo 3 e o passo 4 duas vezes e compara
tabelas, `django_migrations` e contagens preservadas antes/depois.

## Abortar, reverter e limitações

- Falha de pré-condição acontece **antes** do primeiro DDL. Falhas levantadas
  durante a execução da migration são atômicas: o PostgreSQL desfaz o DDL.
  Ainda assim, se o processo morrer entre o commit do DDL e o registro em
  `django_migrations`, o banco pode ficar com as tabelas adotadas sem histórico;
  nesse caso, restaurar o backup verificado.
- **Nunca** execute `migrate zero`, `migrate accounts zero` ou
  `migrate admin zero`. O reverse desaplica `admin.*` antes de `accounts.0001`,
  podendo dropar `django_admin_log`/histórico antes de falhar. Rollback somente
  por restauração de backup; não dropar tabelas nem editar `django_migrations`.
- `accounts.0001` não é reversível por design. Se algo falhar depois do passo 3,
  restaurar o backup verificado; não dropar tabelas manualmente.
- Se houver qualquer linha em `auth_user`, a migration aborta com
  `legacy auth_user contains N row(s)`. Isso é intencional: nenhuma identidade
  é migrada por suposição.
- Nomes históricos de constraints (`auth_user_pkey`, FKs M2M e
  `django_admin_log_user_id_...`) permanecem, mas apontam para `accounts_user`.
  As sequences de identity (por exemplo `auth_user_id_seq`) também mantêm o
  nome histórico. É cosmético; os tipos e as definições foram conferidos.
- A ordem física das colunas de `accounts_user` segue a tabela legada. Django
  acessa por nome, não por posição.
- O content type e as permissões históricas de `auth.User` permanecem no banco
  (nada é apagado). O `accounts.User` ganha o content type/permissões dele no
  `post_migrate`; uma limpeza dos artefatos antigos, se desejada, é uma decisão
  posterior.
- A troca não cria usuário administrador real. O allauth 65.23.1 e o
  django-anymail 15.3 são instalados nas Fases 2/3, mas a API fica fechada pelo
  gate `ACCOUNTS_API_ENABLED=false`; Resend, cadastro público operacional e
  tela de login dependem do checklist de ativação da Fase 3.
- O `/admin/` existente continua ativo, mas esta fase não registra um
  `UserAdmin` próprio para `accounts.User`. O `django.contrib.auth.admin`
  tenta registrar o `auth.User` concreto; como ele está swapped, o
  `AdminSite.register` ignora o registro. Não há seção de usuários no admin
  até a fase administrativa; não criar staff/superusuário nesta entrega.

## Evidência do ensaio (2026-12-08)

PostgreSQL isolado, container `accounts-pg-rehearsal-20261208`, volume
`accounts-rehearsal-pgdata-20261208`, bind `127.0.0.1:55432`. Nenhuma escrita
foi executada contra o banco ativo; apenas leituras de verificação. Os bancos
de ensaio foram preservados.

Comando (credenciais locais omitidas). A imagem da API precisa ser
reconstruída com o `requirements.txt` das Fases 2/3 antes de executá-lo; o
ensaio local desta fase foi executado em um venv isolado com as mesmas
versões fixadas:

```bash
docker run --rm --network host --user "$(id -u):$(id -g)" \
  -e ACCOUNTS_MIGRATION_REHEARSAL=1 \
  -e ACCOUNTS_TEST_PG_HOST=127.0.0.1 \
  -e ACCOUNTS_TEST_PG_PORT=55432 \
  -e ACCOUNTS_TEST_PG_USER=rehearsal \
  -e ACCOUNTS_TEST_PG_PASSWORD=<senha-local-do-ensaio> \
  -v "$PWD/api:/app" --entrypoint python amante-picanha-api:local \
  accounts/tests/rehearse_migrations.py
```

Resultado: exit code 0, `ALL SCENARIOS PASSED`.

O schema legado do ensaio também foi comparado, somente com leituras, com o
banco ativo: colunas, constraints e o conjunto de `django_migrations` das
tabelas `auth_user*`/`django_admin_log` ficaram idênticos.

Cenários comprovados:

- instalação nova com todas as migrations, inclusive `account`/`sites`,
  constraints, M2M, autenticação por e-mail e `LogEntry`;
- legado com admin/auth/contenttypes/sessions aplicados, grupo/permissão e
  sessão preservados, rename das tabelas, FK do admin, `MigrationLoader` sem
  inconsistência, `account`/`sites` aplicados após a virada, usuário/log após a
  transição;
- recusa com um usuário legado: exit code diferente de zero, nenhuma tabela
  `accounts_user`, nenhuma alteração em `django_migrations`, `auth_user` intacta;
- segunda execução sem efeito.

Os nomes dos bancos ficam no rodapé da saída do script e no volume do ensaio.

## Explicação curta para desenvolvedor júnior

`AUTH_USER_MODEL` não é só uma preferência de código: as migrations antigas do
`admin` foram gravadas dependendo do usuário que existia na época. Trocar a
configuração e sair rodando `migrate` faz o Django achar que o histórico está
inconsistente, e as FKs físicas continuam presas em `auth_user`. Por isso a
primeira migration do `accounts` precisa ser aplicada antes da virada, adotando
as tabelas existentes e registrando o fato de verdade — sem `--fake`.

Esta fase entrega o modelo, o manager, as constraints e a transição segura. A
Fase 2 instala o allauth headless e monta a API atrás de um gate fechado; a
Fase 3 entrega transporte Resend, templates e fluxos de confirmação/reset
testados localmente. A tela de login pública, o envio real, o frontend das
páginas de link e a ativação operacional continuam dependendo do checklist
Resend e devem consumir este modelo já estável, sem refazer a fundação do
banco.
