# Textos da página inicial editáveis no painel administrativo

**Data:** 2026-12-27
**Escopo:** textos de apresentação de produto da tela inicial (`/`), incluindo
rodapé e links das redes sociais, editáveis em `/management/home`.

## Intenção e objetivo

Hoje todos os textos da home estão fixos no JSX. A loja precisa ajustar a
comunicação da tela inicial sem depender de deploy:

- capítulos da cena da faca (linha de apoio, título e parágrafo);
- título da seção de destaques e nota de preços das coleções;
- chamada de encomenda personalizada (título, texto, rótulo e link);
- rodapé (marca, CNPJ, texto sobre o site com link, contato por WhatsApp e
  e-mail);
- links das redes sociais (Instagram, Facebook e WhatsApp).

O visitante vê o conteúdo salvo imediatamente; enquanto a leitura carrega ou se
falhar, a home usa os textos atuais como padrão e nunca fica em branco.

## Abordagens consideradas

1. **Campos fixos com padrões (escolhida).** Um registro único no banco com um
   campo por texto, usando os textos atuais como padrão, validação por campo e
   versão otimista. Acompanha a forma como Frete e Pagamentos guardam
   configurações administrativas e dá validação, rótulo e teste explícitos para
   cada texto. Custo: cada texto novo exige campo e migração.
2. **Blocos genéricos chave-valor/JSON (descartada).** Um único registro com
   um mapa de textos e rótulos/validações no código. Evita migração para novos
   textos, mas perde validação por campo no banco/serviço, exige o mesmo
   conhecimento de chaves no formulário e nas URLs/rodapé a validação continuaria
   manual. Não compensa para posições de texto fixas.

## Não objetivos

- Não editar textos dinâmicos da cena (ex.: “Carregando…”, “Faca do …”,
  “Escolha seu time”) nem nomes/imagens dos times.
- Não adicionar, remover ou reordenar capítulos ou ícones de redes sociais;
  ícones, ordem, `alt` e rótulos de acessibilidade ficam fixos.
- Não editar a nota do catálogo de demonstração
  (`Catálogo demonstrativo · Preços ilustrativos`), visível só com
  `VITE_USE_MOCKS=true`; a nota editável é a do catálogo real.
- Não editar textos de produtos, categorias, anúncios, checkout, pagamentos,
  pedidos, frete ou telas de conta.
- Não há editor rich text/HTML/Markdown, upload de imagem, agendamento,
  histórico de alterações, preview ao vivo nem edição concorrente sem conflito.
- Não editar textos de navegação, loader ou “Voltar ao topo”.
- Nenhuma variável de ambiente nova.

## Modelo e campos

Novo app Django `content` com o modelo singleton `HomeContent` (registro em
`pk=1`, criado sob demanda apenas no primeiro `PATCH`). Campos `CharField` para
textos curtos/URLs/e-mail e `TextField` para parágrafos; todos com `default`
igual ao texto atual. Campos de controle: `version` (inteiro, começa em 0,
incrementa a cada atualização bem-sucedida), `created_at` e `updated_at`.

Todos os campos são texto obrigatório, sem HTML, aparados nas pontas e sem
caracteres de controle (U+0000–U+001F, U+007F; portanto sem quebras de linha).
Limites e defaults:

### Topo e capítulos

| Campo | Padrão | Limite |
|---|---|---|
| `hero_eyebrow` | `Amante da Picanha` | 80 |
| `hero_title_line1` | `Acessórios personalizados` | 80 |
| `hero_title_line2` | `para churrasco` | 80 |
| `cut_eyebrow` | `O corte` | 80 |
| `cut_title` | `O fio da lâmina.` | 120 |
| `cut_body` | `Do calcanhar, junto ao cabo, até a ponta, o fio desenha uma curva suave. Na aproximação, a faixa polida junto ao gume reflete a luz e destaca a linha de corte sobre a face texturizada da lâmina.` | 600 |
| `cup_identity_eyebrow` | `O copo · Personalização` | 80 |
| `cup_identity_title` | `Sua paixão em cada brinde.` | 120 |
| `cup_identity_body` | `A personalização leva para o copo aquilo que representa você. O escudo do seu time dá identidade à peça e torna cada encontro ao redor da churrasqueira ainda mais seu.` | 600 |
| `profile_eyebrow` | `O perfil` | 80 |
| `profile_title` | `O dorso da faca.` | 120 |
| `profile_body` | `Vista de lado, a lâmina é larga junto ao cabo e se estreita em direção à ponta. A câmera revela o perfil, a espessura e os detalhes da versão escolhida.` | 600 |
| `cup_set_eyebrow` | `O copo · Seu conjunto` | 80 |
| `cup_set_title` | `Uma identidade, cada detalhe.` | 120 |
| `cup_set_body` | `Faca e copo compartilham a mesma inspiração. A personalização conecta as peças em um conjunto com a sua cara, para acompanhar seus churrascos ou presentear quem divide essa paixão.` | 600 |
| `grip_eyebrow` | `A empunhadura` | 80 |
| `grip_title` | `Os detalhes do cabo.` | 120 |
| `grip_body` | `As cores, os materiais e os desenhos acompanham o contorno arredondado da empunhadura. Escolha um time para explorar sua personalização na lâmina e no cabo.` | 600 |
| `scroll_cue` | `Role para explorar` | 60 |

### Destaques e catálogo

| Campo | Padrão | Limite |
|---|---|---|
| `featured_title` | `Destaques` | 80 |
| `collection_note` | `Preços e disponibilidade sujeitos a confirmação.` | 200 |

`collection_note` substitui apenas a nota exibida quando a coleção contém
anúncios (`product.listing`); a nota do catálogo de demonstração continua fixa.

### Encomenda personalizada

| Campo | Padrão | Limite |
|---|---|---|
| `custom_order_title` | `Não encontrou o que procurava?` | 120 |
| `custom_order_body` | `Fale com nossa equipe e encomende uma faca personalizada do seu jeito.` | 400 |
| `custom_order_cta_label` | `Encomendar faca personalizada` | 80 |
| `custom_order_url` (URL https) | `https://api.whatsapp.com/send?phone=5522981866809&text=Ol%C3%A1!%20Gostaria%20de%20encomendar%20uma%20faca%20personalizada.%20Podem%20me%20ajudar%3F` | 500 |

### Rodapé

| Campo | Padrão | Limite |
|---|---|---|
| `footer_brand` | `© Amante da Picanha` | 120 |
| `footer_document` | `CNPJ 42.442.510/0001-57` | 120 |
| `footer_about_prefix` | `Marca e fotos dos produtos do` | 120 |
| `footer_about_link_label` | `site oficial da Amante da Picanha` | 120 |
| `footer_about_url` (URL https) | `https://www.amantedapicanha.com/` | 500 |
| `footer_about_suffix` | `. Os preços desta apresentação são ilustrativos.` | 300 |
| `footer_contact_prefix` | `Atendimento por` | 80 |
| `footer_whatsapp_label` | `WhatsApp (22) 98186-6809` | 120 |
| `footer_whatsapp_url` (URL https) | `https://api.whatsapp.com/send?phone=5522981866809` | 500 |
| `footer_contact_email_prefix` | `ou pelo e-mail` | 80 |
| `footer_email` (e-mail) | `carlao.a_oliveira@hotmail.com` | 254 |

Renderização do rodapé:

- `<p><strong>{footer_brand}</strong> · {footer_document}</p>`
- `<p>{footer_about_prefix} <a href={footer_about_url}>{footer_about_link_label}</a>{footer_about_suffix}</p>`
- `<p>{footer_contact_prefix} <a href={footer_whatsapp_url}>{footer_whatsapp_label}</a> {footer_contact_email_prefix} <a href="mailto:{footer_email}">{footer_email}</a>.</p>`

O ponto final depois do e-mail continua fixo, como hoje.

### Redes sociais

| Campo | Padrão | Limite |
|---|---|---|
| `social_instagram_url` (URL https) | `https://www.instagram.com/amante_da_picanha/` | 500 |
| `social_facebook_url` (URL https) | `https://www.facebook.com/amantedapicanha20` | 500 |
| `social_whatsapp_url` (URL https) | `https://api.whatsapp.com/send?phone=5522981866809` | 500 |

São 39 campos editáveis no total.

## Validação no servidor

- Texto: deve ser string, sem caracteres de controle; aparar espaços; não pode
  ficar vazio; respeitar o limite do campo.
- URL: após aparar, `https://`, host presente, sem usuário/senha, porta válida,
  sem espaços/controle e até 500 caracteres.
- E-mail: após aparar, válido por `django.core.validators.validate_email`, sem
  espaços/controle e até 254 caracteres.
- Campos desconhecidos e requisição sem nenhum campo para atualizar: erro 400
  em `non_field_errors`.
- Erros de campo retornam `{"code": "validation_error", "detail": "Dados inválidos.", "fields": {campo: [mensagens]}}`; validar todos os campos enviados antes de gravar.
- Atualização é tudo-ou-nada dentro de `transaction.atomic`; se qualquer campo
  falhar, nada é salvo e a versão não muda.
- `expected_version` é obrigatório no `PATCH`: inteiro entre 0 e 2.147.483.647.
  Versão divergente retorna 409
  `{"code": "home_content_conflict", "detail": "Os textos mudaram em outra sessão. Recarregue antes de salvar."}` e não sobrescreve nada.
- Escritores são serializados com lock (advisory lock no PostgreSQL, como em
  Categorias/Pagamentos; fallback de linha para outros bancos). O primeiro
  `PATCH` cria `pk=1`; `PATCH` concorrente na primeira gravação recebe conflito
  depois que o vencedor concluir.
- Leitura (`GET`) não cria registro: sem linha, devolve os padrões e versão 0.

## API

Novo app montado em `config/urls.py`:

- `GET /api/content/home/` (público) → `{"content": {39 campos}}`.
- `GET /api/management/content/home/` (admin) → `{"content": {39 campos, "version": int, "updated_at": ISO|null}}`.
- `PATCH /api/management/content/home/` (admin) → corpo JSON com
  `expected_version` e qualquer subconjunto dos 39 campos (atualização parcial);
  resposta igual ao `GET` administrativo.

Detalhes:

- Todas as respostas usam `private_json` (`Cache-Control: no-store`, `Vary:
  Cookie`), então edições aparecem imediatamente.
- O endpoint administrativo exige administrador pelo `admin_user_or_error`
  (401/403 com os códigos já usados pelo painel) antes de checar o método.
- `PATCH` usa a proteção CSRF normal do Django (sem `csrf_exempt`); o frontend
  envia `X-CSRFToken` obtido pelo helper existente. Falha de CSRF em
  `/api/management/content/` segue o padrão das demais APIs administrativas:
  `api/clients/csrf.py` devolve 403 JSON `{"code": "csrf_failed", ...}`.
- Outros métodos: 405 JSON; corpo inválido: 400; JSON não-objeto ou não
  `application/json`: 400/415; corpo acima de 16 KiB: 413; respostas 5xx
  genéricas sem vazar detalhes internos.

## Frontend público

- `web/src/lib/homeContent.js` exporta `DEFAULT_HOME_CONTENT` e os metadados dos
  39 campos (chave, rótulo, grupo, tipo texto/textarea/URL/e-mail, limite e
  valor padrão). Os padrões existem também no modelo Django; testes cobrem os
  dois lados e a regra é manter os textos iguais.
- `web/src/api/homeContent.js`:
  - `fetchHomeContent({ signal })` valida a resposta pública (chaves exatas,
    tipos, limites, URL https e e-mail) e retorna `ok` ou falha;
  - `fetchManagedHomeContent` e `updateManagedHomeContent` usam o mesmo
    validador acrescido de `version`/`updated_at`, `ensureCsrfToken` e o mapa de
    erros do painel (401→anonymous, 403, 400 validation com `fields`,
    409 `home_content_conflict`→`version_conflict`, 413/415, rede/timeout, 5xx
    incerto, resposta inválida).
- `web/src/hooks/useHomeContent.js`: estado inicial `DEFAULT_HOME_CONTENT`;
  busca quando a chave recebida é `'home'` e aborta ao desmontar/mudar; em
  sucesso substitui o conteúdo; em erro mantém o conteúdo atual (padrão ou
  último carregado) sem alerta na loja.
- Em `App.jsx`, o hook roda com `normalizedPath === '/' ? 'home' : null`.
  Navegar de `/management/home` para `/` refaz a leitura; sair e voltar à home
  também. O conteúdo é passado como `homeContent` para `HomePage` (padrão
  `DEFAULT_HOME_CONTENT`).
- Componentes recebem `content`/`homeContent` com padrão
  `DEFAULT_HOME_CONTENT` para não quebrar usos existentes e testes:
  - `Chapters`: hero (`hero_eyebrow`, `hero_title_line1`, `<br />`,
    `hero_title_line2`), os cinco capítulos e `scroll_cue`.
  - `Socials`: três links fixos na ordem/ícones atuais usando os campos
    `social_*_url`.
  - `HomePage`/`Collection`: `featured_title` no título de Destaques (slug/ID
    `destaques` continua fixo) e `collection_note` na nota quando há anúncios.
  - `Catalog`: seção de encomenda com `custom_order_*` e repassa `content` ao
    `Footer`.
  - `Footer`: renderização descrita acima.

## Painel administrativo

- Nova rota `/management/home` em `App.jsx` e `Management.jsx`; item “Página
  inicial” no menu “Catálogo” do `AdminLayout`, com ícone próprio e
  `aria-current="page"`; seção `home` no `AdminLayout`.
- `ManagementHomeContent.jsx`:
  - estados de carga (“Carregando textos…”), erro com botão “Tentar de novo”,
    sucesso e salvamento;
  - formulário com os grupos “Topo e capítulos” (com subgrupos dos cinco
    capítulos), “Destaques e catálogo”, “Encomenda personalizada”, “Rodapé” e
    “Redes sociais”;
  - inputs/textarea com `maxLength` do metadado e erros por campo vindos de
    `fields` (via `FormField`, `aria-invalid`/`aria-describedby`);
  - botão “Salvar textos” envia todos os campos + `expected_version`; durante
    o envio fica desabilitado (“Salvando…”);
  - sucesso substitui o formulário pela resposta salva e mostra “Textos da
    página inicial salvos.”;
  - conflito (409) mostra a mensagem de conflito e recarrega o conteúdo do
    servidor; resultado incerto (rede/timeout/5xx) avisa que não foi possível
    confirmar o salvamento e recarrega o conteúdo antes de tentar de novo;
  - 401 chama `refresh({ quiet: true })`, como as outras páginas; 403 usa as
    mensagens administrativas existentes;
  - `key={accessKey}` no `Management.jsx`, como as demais páginas.
- Reutilizar as classes existentes de formulário/campos/alertas; adicionar no
  CSS apenas o mínimo para agrupar os fieldsets do formulário.

## Testes

Backend (`api/content/tests/test_home_content.py`):

- padrões do modelo e da API pública sem linha no banco; `GET` não cria linha;
- `GET /api/content/home/` retorna as 39 chaves exatas, reflete atualização,
  não cacheia e recusa métodos diferentes de GET;
- `GET`/`PATCH` administrativo: 401 anônimo, 403 sem autorização/e-mail não
  verificado/conta inativa, administrador autorizado com `version` 0 e
  `updated_at` nulo;
- validação: obrigatório, tipo errado, limite, caractere de controle, URL não
  https/ inválida, e-mail inválido, campo desconhecido, nenhum campo,
  `expected_version` ausente/inválido — tudo 400 sem gravar;
- atualização parcial e completa: aparo, incremento de versão, persistência,
  resposta igual ao GET;
- conflito 409 `home_content_conflict` não sobrescreve;
- fórmula do endpoint: JSON inválido/não objeto, 415, 413, 405;
- CSRF recusado sem token no `PATCH` e aceito com cookie/token;
- ausência de regressão em `makemigrations --check --dry-run`.

Web:

- `web/src/api/homeContent.test.js`: validação de respostas públicas e
  administrativas; `PATCH` envia `expected_version`, campos e CSRF; mapeamento
  de 400/401/403/409/413/415/5xx/rede/resposta inválida;
- `web/src/pages/ManagementHomeContent.test.jsx`: carga e grupos de campos;
  edição e salvamento com versão; erro de campo; conflito com recarga; erro
  incerto com recarga; 401 chama refresh silencioso; erro de carga com retry;
  botão desabilitado salvando;
- `web/src/pages/Management.test.jsx`: link “Página inicial” com href e
  `aria-current`, rota renderiza a seção e chama a API; atualizar mocks de rota;
- `web/src/pages/HomePage.test.jsx`: com `homeContent` customizado aparecem
  hero, capítulos, “Destaques”, nota da coleção, encomenda, rodapé e links
  sociais novos; sem prop usa os padrões atuais;
- `web/src/App.test.jsx`: resposta de `/api/content/home/` altera os textos da
  home; falha/401 mantém os padrões; redirecionamento anônimo de
  `/management/home` continua igual;
- testes existentes de `Collection`/catálogo continuam usando os padrões.

Verificação manual: `npm test`, `npm run lint`, `npm run build` em `web/`;
`manage.py check`, `makemigrations --check --dry-run` e `manage.py test content`
em `api/` com PostgreSQL.

## Implantação e limitações

- Migração aditiva (`content.0001_initial`); requer `migrate` no deploy. Não há
  configuração de ambiente nova.
- Padrões duplicados no backend e no frontend; manter iguais ao mudar textos
  padrão no código.
- Sem polling/preview: outra aba só vê a alteração ao recarregar ou navegar
  para a home; conflitos de edição concorrente são detectados pela versão.
- Textos longos podem alterar a altura dos blocos na home; o layout não é
  garantido para textos fora do tamanho visual atual.
