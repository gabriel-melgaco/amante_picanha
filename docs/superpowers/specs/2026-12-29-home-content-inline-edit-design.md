# Edição direta dos textos da página inicial por administradores

**Data:** 2026-12-29
**Escopo:** edição dos 39 campos de conteúdo da home (`/`) diretamente na
página inicial, com duplo clique, e remoção da página “Página inicial” do
painel administrativo (`/management/home`). Não altera preço, catálogo,
checkout, pagamentos, pedidos, frete ou contas.

## Intenção

Um administrador deve ajustar os textos da home onde eles aparecem, sem abrir
outra tela: duplo clique no texto abre um editor ali mesmo, salva no servidor e
a home passa a mostrar o novo valor. Visitantes e usuários comuns continuam
vendo a home igual, sem qualquer controle de edição.

Todos os campos que já eram editáveis no painel continuam editáveis — textos,
URLs de botões e rodapé, e-mail de contato e links das redes sociais. Por isso
a página “Página inicial” do painel deixa de existir.

## Abordagens consideradas

1. **Edição inline na home, reaproveitando a API administrativa (escolhida).**
   O hook da home carrega `GET /api/management/content/home/` quando o usuário
   é administrador e mantém conteúdo + versão; cada texto vira um alvo de
   duplo clique e um editor flutuante envia `PATCH` parcial com
   `expected_version`. A tela do painel, seu item de menu e sua rota são
   removidos. Custo: o editor flutuante precisa se posicionar sobre a cena 3D
   e o catálogo, e cliques em links/“Role para explorar” precisam ser contidos
   no modo de edição para o duplo clique funcionar.
2. **Manter o painel e apenas adicionar atalhos para a home (descartada).**
   Não atende ao pedido de eliminar a página “Página inicial” do painel e
   duplica os dois lugares de edição.
3. **Editar somente textos visíveis e fixar URLs/e-mail/redes no código
   (descartada).** Perderia campos que hoje são editáveis no painel; o usuário
   confirmou que todos devem continuar editáveis.

## Restrições e segurança

- O servidor continua sendo a autoridade: `GET`/`PATCH`
  `/api/management/content/home/` já exigem administrador verificado
  (`admin_user_or_error`), validam todos os campos, usam lock e versão
  otimista e respondem `409 home_content_conflict` sem sobrescrever. Nenhuma
  mudança de backend, endpoint ou migração é necessária.
- No frontend, a edição só é habilitada quando `status === 'authenticated'` e
  `capabilities.can_access_admin === true`. Usuário comum ou anônimo não vê
  barra de edição, destaque, cursor ou editor; duplo clique não faz nada. Se a
  permissão cair ou a sessão expirar, o editor fecha e a home volta a carregar
  o conteúdo público.
- Continua sem HTML/Markdown, rich text, upload, histórico, preview ao vivo ou
  edição concorrente sem conflito. Os limites, tipos e validações dos 39
  campos são os já definidos em `web/src/lib/homeContent.js` e no backend.

## Carregamento e estado

- `useHomeContent(refreshKey, { canEdit = false })` mantém os campos atuais e
  passa a retornar também `version`, `saving`, `errorKind`, `saveFields` e
  `reload`:
  - visitante: usa `fetchHomeContent` (API pública) como hoje;
  - administrador: usa `fetchManagedHomeContent` (conteúdo + `version`);
  - em falha, mantém o último conteúdo carregado (ou os padrões) e marca erro;
    o administrador vê erro e “Tentar de novo” na barra de edição;
  - ao salvar, envia somente os campos do editor + `expected_version`
    (`PATCH` parcial já suportado), atualiza conteúdo e versão com a resposta;
  - em conflito ou resultado incerto (rede/timeout/5xx), recarrega o conteúdo
    administrativo.
- `App.jsx` deixa de chamar `useHomeContent` diretamente. A rota `/` passa por
  um componente dentro do `AuthProvider` que lê `useAuth`, calcula `canEdit` e
  fornece o estado ao `HomeContentEditorProvider`. `HomePage` e os componentes
  continuam aceitando `homeContent`/`content` como antes, então testes e usos
  sem o provider seguem renderizando texto simples.

## Edição na página inicial

### Alvos editáveis

Um componente `EditableText` envolve cada valor já renderizado, preservando
tags, classes, `href`, `alt` e a árvore acessível atuais quando não há edição.
Em modo administrador ele recebe `pointer-events: auto` (os capítulos da cena
têm `pointer-events: none`), destaque discreto ao passar o mouse, `title`
orientando o duplo clique e suporte de teclado (Enter/F2 com o alvo focado).

Mapeamento dos 39 campos:

- **Capítulos:** `hero_eyebrow`; `hero_title_line1` e `hero_title_line2`
  separados no `<h1>`; `*_eyebrow`, `*_title`, `*_body` dos cinco capítulos;
  `scroll_cue` no botão “Role para explorar”.
- **Destaques/catálogo:** `featured_title` no título de Destaques (slug
  `destaques` continua fixo); `collection_note` na nota exibida quando a
  coleção tem anúncios (qualquer ocorrência visível edita o mesmo campo; a
  nota do catálogo de demonstração continua fixa).
- **Encomenda:** `custom_order_title`, `custom_order_body` e o par
  `custom_order_cta_label` + `custom_order_url` no botão.
- **Rodapé:** `footer_brand`, `footer_document`, `footer_about_prefix` e
  `footer_about_suffix`, o par `footer_about_link_label` +
  `footer_about_url`, `footer_contact_prefix`, o par `footer_whatsapp_label` +
  `footer_whatsapp_url`, `footer_contact_email_prefix` e `footer_email`
  (o próprio texto do link `mailto:`).
- **Redes sociais:** duplo clique no ícone do Instagram, Facebook ou WhatsApp
  edita `social_instagram_url`, `social_facebook_url` ou
  `social_whatsapp_url`.

Em modo administrador, cliques simples em links editáveis (botão de
encomenda, links do rodapé, redes sociais) e no texto de “Role para explorar”
são interceptados em fase de captura para não navegar/abrir aba nem rolar a
página antes do duplo clique. Fora do modo administrador o comportamento
normal permanece intacto.

### Editor flutuante

- Só existe um editor por vez. O duplo clique abre um painel flutuante
  (`position: fixed`, via portal para `document.body`, reposicionado em
  scroll/resize) próximo ao elemento clicado.
- Campos exibidos: o campo de texto e, quando for link, o campo de URL/e-mail
  relacionado; duplo clique no ícone social mostra só a URL correspondente.
  Cada campo usa `FormField` com o rótulo, `maxLength`, tipo e limites de
  `HOME_CONTENT_FIELDS` (textarea para textos longos, `https://` como dica de
  URL). O formulário tem `noValidate`; a validação final é sempre do servidor.
- Ações “Salvar” e “Cancelar”, “Salvando…” desabilitado durante o envio, Esc
  fecha quando não está salvando e o foco vai para o primeiro campo ao abrir.
- Resultado do salvamento:
  - sucesso: fecha o editor, atualiza a home com a resposta e mostra
    “Texto atualizado.” na barra de edição;
  - validação 400: mantém o editor aberto e mostra as mensagens por campo (e
    `non_field_errors` no topo);
  - conflito 409: fecha o editor, mostra “Os textos mudaram em outra sessão.
    Recarregue antes de salvar.” e recarrega o conteúdo administrativo;
  - resultado incerto: fecha o editor, mostra “Não foi possível confirmar o
    salvamento. Os dados foram recarregados; confira antes de tentar de novo.”
    e recarrega;
  - 401: chama `refresh({ quiet: true })`; 403/verificação/inatividade/CSRF e
    demais erros usam as mensagens administrativas existentes, com fallback
    “Não foi possível salvar os textos da página inicial.”.
- Editar só é permitido quando a versão administrativa está carregada; durante
  carga, falha, conflito ou troca de usuário o editor é fechado.

### Barra do administrador

Para administradores na home, uma barra fixa discreta mostra:

- “Duplo clique em um texto para editar.” quando pronto;
- “Carregando textos para edição…” durante a carga;
- erro de carga com botão “Tentar de novo”;
- o aviso mais recente de sucesso, conflito, incerteza ou acesso, até a
  próxima edição ou recarga.

Visitantes e usuários comuns não veem a barra.

## Remoção da página administrativa

- Remover o item “Página inicial” e o ícone próprio de `AdminLayout.jsx`.
- Remover `showHomeContent`, a seção `home` e o ramo de renderização de
  `Management.jsx`, além do import de `ManagementHomeContent`.
- Remover a rota `/management/home` de `App.jsx`; o endereço antigo cai no
  redirecionamento existente `*` → `/` (a própria home). O restante de
  `/management` e sua proteção de acesso não muda.
- Apagar `ManagementHomeContent.jsx` e seu teste; remover o CSS
  `.home-content-form` que ficar sem uso.
- Ajustar testes de `Management`, `App` e `AdminLayout` que esperavam o link,
  a rota ou a página.

## Testes e verificação

- `useHomeContent`: visitante usa API pública; administrador usa API
  administrativa e guarda versão; troca de `canEdit` refaz a leitura; salvar
  envia só os campos alterados + versão e atualiza conteúdo/versão; conflito e
  incerto disparam recarga; erro preserva conteúdo; retry e abort continuam.
- Edição inline (via `HomePage` com provider ou `App`): sem admin não há
  barra nem destaque e duplo clique não abre editor; com admin, os 39 campos
  estão mapeados (`data-home-edit-field` cobre exatamente `HOME_CONTENT_KEYS`);
  duplo clique em texto/textarea salva com `PATCH` parcial e atualiza a tela;
  par rótulo+URL, e-mail e ícone social editam os campos certos; Cancelar/Esc
  fecham sem salvar; validação mantém o editor e mostra erro por campo;
  conflito/incerto fecham, mostram aviso e recarregam; cliques em links e no
  botão de rolagem não navegam/rolam em modo admin; links normais continuam
  funcionando sem admin.
- `App.test.jsx`: home de administrador carrega `GET` administrativo e mostra a
  barra; visitante continua usando `GET` público; `/management/home` não
  renderiza mais página administrativa e cai na home.
- `Management.test.jsx`: menu não contém “Página inicial”; demais rotas e
  proteção de acesso inalteradas.
- `api/content/tests/test_home_content.py` permanece como regressão (API já
  cobre PATCH parcial, autorização, CSRF, validação e conflito).
- Verificação: `npm test`, `npm run lint`, `npm run build` em `web/`; testes
  `content` no backend; sem nova migração.

## Limitações

- Um editor por vez; abrir outro descarta o rascunho não salvo do anterior.
- Conflito ou resultado incerto descarta o rascunho e recarrega o servidor,
  como já acontecia no painel; não há mesclagem campo a campo.
- Em modo administrador, links editáveis não abrem o destino com clique
  simples, pois o duplo clique é usado para editar.
- Textos longos continuam sujeitos ao layout atual da home; não há preview
  isolado nem ajuste automático de tamanho.
