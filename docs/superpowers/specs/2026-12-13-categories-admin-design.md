# Categorias hierárquicas e área administrativa — design

Data: 2026-12-13
Estado: aprovado pelo escopo da tarefa

## Objetivo

Criar o cadastro real de categorias em um app Django independente, com
hierarquia de profundidade livre, disponibilidade efetiva calculada pelos
ancestrais e administração React em `/management/categories`. Os produtos
atuais continuam na fonte existente e se ligam às categorias pelo slug
temporário `category`.

## Não objetivos

- Produtos, anúncios, estoque, preços, pagamento ou imagens.
- Exclusão definitiva de categorias.
- Permissões configuráveis por operação ou cadastro de administradores.
- Redesign do painel administrativo.

## Modelo

`categories.Category` é autorreferenciada:

| Campo | Regra |
|---|---|
| `name` | obrigatório, texto sem NUL, 1..120 caracteres |
| `description` | opcional, texto, até 2.000 caracteres |
| `slug` | único no banco, ASCII minúsculo, 1..80 caracteres |
| `parent` | FK para `self`, nula ou existente, `on_delete=PROTECT` |
| `sort_order` | inteiro 0..2.147.483.647 |
| `is_active` | booleano; estado próprio |
| `created_at` / `updated_at` | automáticos |

A constraint `categories_no_self_parent` recusa `parent_id = id`. As demais
regras de topologia são validadas no serviço. Não há endpoint `DELETE`.

### Slug

- Um slug informado é normalizado: NFKD, remoção de acentos, minúsculas,
  trechos não alfanuméricos viram `-`, hífens repetidos são fundidos.
- Sem slug no `POST`, o slug é derivado do nome pela mesma normalização.
- Se o slug resultante colidir, a resposta é `409 slug_conflict`; o servidor
  nunca renomeia uma categoria existente nem acrescenta sufixo silencioso.
- Editar o nome não altera o slug. O slug só muda com um `PATCH` explícito.
- O seed preserva `facas`, `tabuas` e `diversos` exatamente.

### Disponibilidade

`is_active` é o estado próprio. A disponibilidade efetiva é
`is_active` do nó **e** de todos os ancestrais. Nada é gravado nos filhos:
inativar a mãe não altera o estado individual deles. `blocked_by` na leitura
administrativa aponta para o ancestral inativo mais próximo (não para o
próprio nó).

Leituras carregam todas as categorias em uma consulta e calculam caminho,
disponibilidade e ordenação em memória, sem N+1. A ordenação entre irmãos é
`sort_order`, `name`, `id`.

## API

Administrativas, sempre revalidando usuário ativo, e-mail principal
verificado e a concessão `accounts.access_admin_panel`:

- `GET /api/management/categories/`
  - retorna `{count, results}` com todas as categorias, inclusive inativas e
    bloqueadas;
  - filtros opcionais `q` (nome, slug ou caminho), `is_active=true|false`
    (estado próprio) e `available=true|false` (estado efetivo);
  - sem paginação nesta fase: a árvore completa é necessária para o seletor
    de pai; não há truncamento silencioso.
- `POST /api/management/categories/`
  - campos aceitos: `name`, `description`, `slug`, `parent`, `sort_order`,
    `is_active`; `slug` pode ser omitido.
- `GET /api/management/categories/<id>/`
- `PATCH /api/management/categories/<id>/`
  - mesmos campos, todos opcionais; `parent: null` move para a raiz.

Público, sem login:

- `GET /api/categories/`
  - retorna `{count, results}` com somente nós efetivamente ativos;
  - cada item: `id`, `name`, `slug`, `parent_id`, `path`, `depth`;
  - `path` é o caminho legível (ex.: `Facas / Caça`);
  - sem paginação: a lista precisa ser completa para montar menu e catálogo;
  - não expõe estado, descrição, usuários ou campos internos.

Erros são JSON seguros, com `code`, `detail` e, quando aplicável, `fields`
limitado a chaves conhecidas. Validação (inclusive topologia e ciclos): 400;
conflito de slug ou escrita concorrente: 409; inexistente: 404; sessão:
401/403; método: 405. Respostas
administrativas usam `private, no-store` e `Vary: Cookie.

## Hierarquia transacional

Toda escrita passa por `services.create_category` / `update_category`:

1. `transaction.atomic()`.
2. `pg_advisory_xact_lock` com uma chave fixa do app; todos os escritores da
   API entram na mesma fila antes de ler ou alterar topologia.
3. Bloqueio da linha alvo (`select_for_update`) e do pai.
4. Validação de pai existente, auto-parentesco e caminho de ancestrais
   (ciclo indireto).
5. Escrita; `IntegrityError` de slug vira conflito seguro.

A ordem fixa (lock global, depois linhas) evita deadlock entre A→B e B→A.
Duas escritas concorrentes opostas são serializadas: a segunda enxerga a
primeira e recusa o ciclo. PostgreSQL é o alvo; a suíte de concorrência usa
conexões independentes.

## Seed

`0002_seed_legacy_categories` insere por slug apenas os três registros
ausentes (`facas`/Facas/0, `tabuas`/Tábuas/1, `diversos`/Diversos/2).
Slug já existente não é renomeado, reativado nem sobrescrito. O reverse é
no-op; nenhuma execução apaga dados administrativos.

## Integração pública

- `useCategories` consulta a API pública e revalida ao voltar ao catálogo
  (mudança de rota) e ao retornar à aba; falha mostra indisponibilidade e
  botão de nova tentativa, sem categorias hardcoded e sem tocar no carrinho.
- `groupProducts(products, categories)` descarta produtos cujo slug não
  esteja na projeção pública. Raízes ativas aparecem mesmo sem itens;
  subcategorias aparecem quando têm itens, com o caminho no título.
- Menu, agrupamento e busca usam a mesma lista pública. Os hashes
  `/#facas`, `/#tabuas` e `/#diversos` continuam funcionando.
- Categorias novas sem produtos existem no cadastro sem produto inventado.

## Administração React

- As rotas `/management*` usam um shell administrativo de largura total, com
  menu lateral fixo (drawer no mobile), inspirado no layout do Fluxo Roastery.
  O menu público do catálogo não é renderizado nessas rotas.
- `Management` mantém o gate de `/api/accounts/admin/access/` em acesso
  direto e ganha navegação “Visão geral” / “Categorias”. A concessão fica
  vinculada à identidade e à capacidade atuais; troca de conta ou perda de
  capacidade invalida a concessão e remonta a lista privada, descartando
  rascunho, mensagens e respostas atrasadas.
- `/management/categories` usa o mesmo gate e lista a árvore com caminho,
  estado próprio e disponibilidade efetiva.
- Formulário cria raiz/subcategoria e edita; o seletor de pai exclui a
  própria categoria e seus descendentes.
- Inativação pede confirmação com o impacto na subárvore; não há Excluir.
- Falha preserva o rascunho; envio pendente bloqueia duplo envio e a
  substituição do editor por Nova categoria, Editar ou Adicionar
  subcategoria (inclusive ativação/inativação); resultado incerto não é
  repetido automaticamente nem declarado como criado. Cada resposta só
  altera o editor que originou a operação.
- O item “Área administrativa” em `AccountPanel` só aparece quando
  `capabilities.can_access_admin === true`, fecha o painel e navega para
  `/management`. O gate do servidor continua sendo a autoridade.
