# Edição inline do conteúdo da página inicial — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Permitir que administradores editem os 39 campos da página inicial com duplo clique na própria home, salvando via `PATCH` parcial versionado, e remover a página “Página inicial” do painel administrativo.

**Architecture:** `useHomeContent` carrega a API pública para visitantes e a administrativa (com `version`) para administradores, expondo `saveFields` e `reload`. Um provider de edição na rota `/` abre um único editor flutuante para os alvos `EditableText` mapeados nos componentes da home; a API administrativa existente continua validando autorização, campos e conflito de versão. A rota, o menu e a página `/management/home` são removidos.

**Tech Stack:** React 19, React Router, Vite, Vitest + Testing Library, CSS existente; Django apenas como regressão (sem alterações).

**Spec:** `docs/superpowers/specs/2026-12-29-home-content-inline-edit-design.md`

## Global Constraints

- Não alterar backend, endpoints, modelo, migração, validações ou limites: reutilizar `GET/PATCH /api/management/content/home/` e `GET /api/content/home/` como estão. O servidor é a autoridade de autorização.
- Os 39 campos de `HOME_CONTENT_FIELDS`, chaves, rótulos, tipos, limites e padrões permanecem exatamente iguais.
- UI de edição somente quando `status === 'authenticated'` e `capabilities.can_access_admin === true`; visitante/usuário comum não vê barra, `data-home-edit-field`, classe `home-editable` nem editor, e o HTML/comportamento público deve continuar igual.
- `PATCH` envia somente os campos do editor + `expected_version`; nunca enviar `version`/`updated_at` no corpo.
- Mensagens/valores exatos: dica `Duplo clique em um texto para editar.`; carga `Carregando textos para edição…`; erro de carga `Não foi possível carregar os textos para edição.` com botão `Tentar de novo`; sucesso `Texto atualizado.`; conflito `Os textos mudaram em outra sessão. Recarregue antes de salvar.`; incerto `Não foi possível confirmar o salvamento. Os dados foram recarregados; confira antes de tentar de novo.`; fallback `Não foi possível salvar os textos da página inicial.`; botões `Salvar`, `Salvando…`, `Cancelar`.
- Em modo admin, cliques simples em links editáveis e no alvo de `scroll_cue` não podem navegar/abrir aba nem rolar; o duplo clique abre o editor. Fora do modo admin, o comportamento normal permanece.
- Sem novas dependências, sem variáveis de ambiente novas, sem tocar nas alterações de pagamentos já presentes no workspace. Commits locais por tarefa, adicionando apenas os arquivos da tarefa.
- Código/comentários em inglês; interface, testes e documentação em português. Comandos web em `web/` (`npm test -- ...`, `npm test`, `npm run lint`, `npm run build`).

## Review Focus

- Sessão/permissão muda enquanto o editor está aberto ou durante um save (401/403, logout, troca de usuário): o editor fecha, nenhum rascunho é salvo com permissão revogada e `401` dispara `refresh({ quiet: true })` — testes em Tasks 1, 2 e 4.
- Duplo clique em link/botão de rolagem em modo admin: cliques simples são suprimidos sem impedir o `dblclick`, e sem admin o link continua clicável — testes em Task 2 e Task 3.
- Conflito 409 ou resultado incerto/timeout/5xx: editor fecha, aviso permanece visível, conteúdo é recarregado do servidor e o rascunho não sobrescreve nada — testes em Tasks 1 e 2.
- Campos com múltiplas ocorrências ou texto longo (`collection_note`, textareas de 600 caracteres): só o alvo clicado abre editor, o save atualiza o campo uma vez, e o painel respeita `maxLength`/viewport — testes em Task 2 e Task 3.
- Respostas assíncronas após desmontar/fechar o editor: não atualizam estado desmontado nem reabrem o painel; recarregar ao salvar invalida a versão antiga — testes em Task 1.

---

### Task 1: `useHomeContent` com carga administrativa, versão e salvamento parcial

**Files:**
- Modify: `web/src/hooks/useHomeContent.js`
- Test: `web/src/hooks/useHomeContent.test.js`

**Interfaces:**
- Produces `useHomeContent(refreshKey, { canEdit = false } = {})` retornando:
  - `content: Record<string,string>` (somente as 39 chaves de `HOME_CONTENT_KEYS`);
  - `status: 'idle'|'loading'|'success'|'error'`;
  - `version: number|null` (preenchido somente quando `canEdit` e a carga administrativa deu certo);
  - `saving: boolean`;
  - `errorKind: string|null` (kind da última falha de carga);
  - `saveFields(changes: Record<string,string>) => Promise<Result>`;
  - `reload() => void`.
- Consumes de `web/src/api/homeContent.js`: `fetchHomeContent`, `fetchManagedHomeContent`, `updateManagedHomeContent`; de `web/src/lib/homeContent.js`: `HOME_CONTENT_KEYS`, `DEFAULT_HOME_CONTENT`.

- [ ] **Step 1: Escrever os testes falhando do hook**

Atualizar o mock de `../api/homeContent.js` para incluir `fetchManagedHomeContent` e `updateManagedHomeContent`. Ajustar o teste de `null` para esperar também `version: null`, `saving: false`, `errorKind: null`, `saveFields: expect.any(Function)`, `reload: expect.any(Function)`. Adicionar testes com `deferred()` para promessas pendentes:

```js
it('loads managed content and version for administrators', async () => {
  fetchManagedHomeContent.mockResolvedValueOnce({
    kind: 'ok', status: 200,
    content: { ...DEFAULT_HOME_CONTENT, hero_eyebrow: 'Topo admin', version: 3,
      updated_at: '2026-12-29T12:00:00+00:00' },
  })
  const { result } = renderHook(() => useHomeContent('home', { canEdit: true }))
  await waitFor(() => expect(result.current.status).toBe('success'))
  expect(fetchManagedHomeContent).toHaveBeenCalledTimes(1)
  expect(fetchHomeContent).not.toHaveBeenCalled()
  expect(result.current.version).toBe(3)
  expect(result.current.content.hero_eyebrow).toBe('Topo admin')
  expect(result.current.content).not.toHaveProperty('version')
})
```

Outros testes obrigatórios:
- `refetches with the public endpoint when canEdit turns false` e refaz a leitura administrativa quando `canEdit` vira `true` (rerender com `key='home'` e opções `{ canEdit: false }`/`{ canEdit: true }`).
- `saves only changed fields with expected_version and updates content/version`: mock `updateManagedHomeContent` ok com `hero_eyebrow: 'Novo'`, `version: 1`; chamar `result.current.saveFields({ hero_eyebrow: 'Novo' })`; esperar chamada exata `{ expected_version: 0, hero_eyebrow: 'Novo' }` (sem `version`/`updated_at`), retorno `{ kind: 'ok', ... }`, `content.hero_eyebrow === 'Novo'`, `version === 1`; durante promessa pendente `saving === true`.
- `returns unavailable without calling the API when version is unknown`.
- `reloads managed content after conflict or uncertain save`: para `version_conflict`, `network`, `timeout` e `uncertain`, `fetchManagedHomeContent` é chamado 2 vezes e o estado passa a refletir a segunda resposta; `validation` não recarrega nem muda versão.
- `keeps content and exposes errorKind when the admin load fails`, depois `reload()` recupera.
- `reload` e abort no desmonte continuam como os testes atuais; salvar após desmontar não lança nem chama setState (pode ser coberto com `unmount()` durante promessa pendente).

- [ ] **Step 2: Rodar os testes e confirmar falha**

Run: `cd web && npm test -- src/hooks/useHomeContent.test.js`
Expected: FAIL (novos testes/opções ainda não implementados).

- [ ] **Step 3: Implementar o hook**

Em `useHomeContent.js`:
- `contentFrom(source)` monta `Object.fromEntries(HOME_CONTENT_KEYS.map(key => [key, source[key]]))`.
- Estado único `{ content: DEFAULT_HOME_CONTENT, status: 'idle', version: null, errorKind: null }`, `saving` e `attempt`; `mounted` ref com cleanup.
- Efeito em `[refreshKey, canEdit, attempt]`: se `refreshKey !== 'home'`, não busca; senão define `status: 'loading'`, `version: null`, `errorKind: null`, aborta em cleanup e chama `canEdit ? fetchManagedHomeContent : fetchHomeContent`; em `ok` guarda `contentFrom(result.content)`, `status: 'success'`, `version: canEdit ? result.content.version : null`; em falha mantém `content` e guarda `status: 'error'`, `version: null`, `errorKind: result.kind ?? 'network'`.
- `saveFields = useCallback(async changes => ...)`: se `version === null || saving`, retorna `{ kind: 'unavailable', status: 0 }`; senão marca `saving`, chama `updateManagedHomeContent({ expected_version: version, ...changes })` com try/catch → `{ kind: 'uncertain', status: 0 }`; em `ok` atualiza `content`/`version`/`status: 'success'`; em `version_conflict`, `network`, `timeout` ou `uncertain` incrementa `attempt`; sempre devolve o resultado e limpa `saving` se montado.
- `reload = useCallback(() => setAttempt(value => value + 1), [])`; retornar `{ ...state, saving, saveFields, reload }`.

- [ ] **Step 4: Rodar os testes e confirmar sucesso**

Run: `cd web && npm test -- src/hooks/useHomeContent.test.js`
Expected: PASS.

- [ ] **Step 5: Commit local**

```bash
git add web/src/hooks/useHomeContent.js web/src/hooks/useHomeContent.test.js
git commit -m "Carrega e salva conteúdo da home para administradores"
```

---

### Task 2: Contexto, alvo editável e editor flutuante na home

**Files:**
- Modify: `web/src/lib/homeContent.js` (exportar `HOME_CONTENT_FIELD_MAP`)
- Create: `web/src/lib/HomeContentEditorContext.jsx`
- Create: `web/src/components/EditableText.jsx`
- Create: `web/src/components/HomeContentEditor.jsx`
- Create: `web/src/components/HomeContentEditor.test.jsx`
- Modify: `web/src/styles.css`

**Interfaces:**
- `HOME_CONTENT_FIELD_MAP: Record<string, FieldMeta>` derivado de `HOME_CONTENT_FIELDS` por `field.key`.
- `useHomeContentEditor()` retorna o valor do contexto ou `null`.
- `EditableText({ as: Tag = 'span', field, value, related = [], children, className, ...props })`: sem editor pronto renderiza `<Tag className={className} {...props}>{children ?? value}</Tag>`; com editor pronto adiciona `className="home-editable ..."`, `data-home-edit-field={field}`, `tabIndex={0}`, `title="Duplo clique ou Enter para editar"`, impede click simples (`onClickCapture` com `preventDefault` + `stopPropagation`) e abre o editor em `onDoubleClick` ou `onKeyDown` Enter/F2 usando `event.currentTarget` como âncora.
- `HomeContentEditorProvider({ canEdit = false, version, status, errorKind, saving, content, saveFields, reload, onSessionExpired, children })` fornece `{ canEditReady, openEditor, closeEditor, saving, fieldErrors, saveValues }`, onde:
  - `canEditReady = Boolean(canEdit && version !== null)`;
  - `openEditor({ field, related = [], anchor })` ignora se `!canEditReady || saving`, limpa aviso e abre sessão `{ id, field, fields: [field, ...related únicos], anchor }`;
  - `saveValues(values)` chama `saveFields(values)` e trata os resultados conforme as mensagens do Global Constraints, fechando a sessão em sucesso/conflito/incerto/erros de acesso e mantendo-a aberta, com `fieldErrors = result.fields`, somente em `validation`.
- Consome `useAuth`? Não: `onSessionExpired` é callback recebido.

- [ ] **Step 1: Escrever os testes falhando do editor**

Criar `HomeContentEditor.test.jsx` com um harness que renderiza `HomeContentEditorProvider` + `EditableText` (texto simples e link com `related=['custom_order_url']`), usando `DEFAULT_HOME_CONTENT`, `saveFields` mockado e `userEvent`. Testes obrigatórios:

```jsx
it('does nothing and hides the bar for non-admins', () => {
  const { container } = renderHarness({ canEdit: false })
  expect(container.querySelector('.home-edit-bar')).toBeNull()
  expect(container.querySelector('[data-home-edit-field]')).toBeNull()
  fireEvent.doubleClick(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow))
  expect(screen.queryByRole('textbox')).toBeNull()
})

it('opens on double click and saves only that field', async () => {
  saveFields.mockResolvedValue({ kind: 'ok', status: 200 })
  const { container } = renderHarness()
  await user.dblClick(screen.getByText(DEFAULT_HOME_CONTENT.hero_eyebrow))
  expect(screen.getByText('Duplo clique em um texto para editar.')).toBeInTheDocument()
  const input = screen.getByLabelText('Topo — linha de apoio')
  await user.clear(input); await user.type(input, 'Topo novo')
  await user.click(screen.getByRole('button', { name: 'Salvar' }))
  expect(saveFields).toHaveBeenCalledWith({ hero_eyebrow: 'Topo novo' })
  expect(screen.getByText('Texto atualizado.')).toBeInTheDocument()
  expect(screen.queryByLabelText('Topo — linha de apoio')).toBeNull()
  expect(container.querySelector('[data-home-edit-field="hero_eyebrow"]')).not.toBeNull()
})
```

Outros casos obrigatórios:
- `link pair editor sends label and URL` (duplo clique no link abre `Texto do botão de encomenda` e `Link do botão de encomenda (URL https)`; edita ambos e envia as duas chaves); `social URL editor opens only the URL field` (alvo com filho `<img>`/ícone e `field="social_instagram_url"`).
- `admin click on editable link is blocked and double click still opens editor`: adicionar listener nativo de `click` no `window`/âncora e confirmar que clique simples em modo admin não dispara; com `canEdit: false` o listener é chamado.
- `shows field validation and keeps the editor open`: `saveFields` retorna `validation` com `{ hero_eyebrow: ['Este campo é obrigatório.'], non_field_errors: ['Erro geral'] }`; input fica `aria-invalid="true"`, erro visível, editor permanece.
- `closes without saving on Cancel and Escape`.
- `shows conflict and uncertain messages and closes the editor` com os textos exatos do Global Constraints; `shows admin access messages` para `anonymous` (chama `onSessionExpired`), `denied` e fallback.
- `shows loading/error retry bar only for admins`: `canEdit=true, version=null, status='loading'` → `Carregando textos para edição…`; `status='error'` → mensagem + botão `Tentar de novo` que chama `reload`; `canEdit=false` não mostra bar.
- `closes the editor when the version becomes null` via rerender com `version={null}`.
- `disables actions while saving` e `long fields use textarea with maxLength` (ex.: `cut_body` rows/textarea e `maxLength=600`).

- [ ] **Step 2: Rodar os testes e confirmar falha**

Run: `cd web && npm test -- src/components/HomeContentEditor.test.jsx`
Expected: FAIL (componentes/módulos ausentes).

- [ ] **Step 3: Implementar contexto, alvo editável, provider, painel, barra e CSS**

- `HomeContentEditorContext.jsx`: `createContext(null)` + `useHomeContentEditor = () => useContext(...)`.
- `EditableText.jsx`: lógica da interface; preservar `className` original quando não editável e compor `home-editable` só no modo admin.
- `HomeContentEditor.jsx`:
  - Provider calcula `canEditReady`, guarda `session`, `notice` e `fieldErrors`; fecha sessão em `useEffect` quando `!canEditReady`; `openEditor` limpa `notice`; `saveValues` implementa os resultados (`ok` → notice sucesso; `validation` → fieldErrors; `version_conflict`/incerto → notice erro + fecha; `anonymous`/`denied`/`forbidden`/`verification_required`/`inactive`/`csrf` → fecha + `adminErrorMessage` e chama `onSessionExpired` em `anonymous`; demais → fallback).
  - Renderiza `<HomeContentEditorContext.Provider value={...}>{children}</HomeContentEditorContext.Provider>` e, quando `canEdit`, a barra fixa + `createPortal` do painel em `document.body`.
  - Barra: dica quando `canEditReady && !notice`; carga/erro com `reload`; `notice` com `role="alert"` para erro e `role="status"` para sucesso.
  - Painel: `form` com `noValidate`, `aria-label` derivado do primeiro campo/título, campos via `FormField` (`id={`home-editor-${field}`}`, label/kind/maxLength do `HOME_CONTENT_FIELD_MAP`, `rows={3}` para textarea, hint `Somente https://` para URL), erro `fieldText(fieldErrors[field])`, `non_field_errors` em `<p className="field-error" role="alert">`; botões `Salvar`/`Salvando…` e `Cancelar`; foco no primeiro input/textarea ao abrir; Escape fecha se `!saving`; posição `fixed` calculada de `anchor.getBoundingClientRect()` e `panelRef` (largura `min(22rem, innerWidth - 1rem)`, reposiciona em scroll capturado e resize, evita sair da viewport).
- `styles.css`: adicionar `.home-editable` (`pointer-events:auto`, outline/hover/focus, cursor), `.home-edit-bar` (+ variações erro/sucesso, botão), `.home-content-editor` (+ textarea/resize/max-height) com z-index acima da barra/nav; manter o restante do CSS existente intacto.

- [ ] **Step 4: Rodar os testes e confirmar sucesso**

Run: `cd web && npm test -- src/components/HomeContentEditor.test.jsx`
Expected: PASS.

- [ ] **Step 5: Commit local**

```bash
git add web/src/lib/homeContent.js web/src/lib/HomeContentEditorContext.jsx web/src/components/EditableText.jsx web/src/components/HomeContentEditor.jsx web/src/components/HomeContentEditor.test.jsx web/src/styles.css
git commit -m "Adiciona editor inline de conteúdo da home"
```

---

### Task 3: Aplicar `EditableText` aos 39 campos da home

**Files:**
- Modify: `web/src/components/Chapters.jsx`
- Modify: `web/src/components/Socials.jsx`
- Modify: `web/src/components/Collection.jsx`
- Modify: `web/src/components/Catalog.jsx`
- Modify: `web/src/components/Footer.jsx`
- Modify: `web/src/pages/HomePage.jsx`
- Test: `web/src/pages/HomePage.test.jsx`

**Interfaces:**
- Consome `EditableText`, `HomeContentEditorProvider` e `HOME_CONTENT_KEYS`.
- `Collection({ slug, title, products, searchHit, content, titleField = null })`: quando `titleField` existe, o `h2` envolve `<EditableText field={titleField} value={title} />`; `HomePage` passa `titleField="featured_title"` somente na coleção de Destaques.
- Todos os componentes continuam funcionando sem provider (`HomeContentEditorContext` ausente → texto normal).

- [ ] **Step 1: Escrever os testes falhando da home**

Em `HomePage.test.jsx`, criar `renderEditableHome(homeContent, overrides)` que envolve `HomePage` em `HomeContentEditorProvider` com `canEdit`, `version`, `status`, `content`, `saveFields`, `reload`, `onSessionExpired` e usa produtos com `listing: true, featured: true`. Adicionar:

```jsx
it('maps all editable home fields only for administrators', () => {
  const { container } = renderEditableHome(undefined, { canEdit: true, version: 0 })
  const fields = new Set(
    [...container.querySelectorAll('[data-home-edit-field]')]
      .map(node => node.getAttribute('data-home-edit-field')),
  )
  expect(fields).toEqual(new Set(HOME_CONTENT_KEYS))
})

it('keeps public home free of editing affordances', () => {
  const { container } = renderEditableHome(undefined, { canEdit: false, version: null })
  expect(container.querySelector('[data-home-edit-field]')).toBeNull()
  expect(container.querySelector('.home-edit-bar')).toBeNull()
})
```

Adicionar também:
- `edits the CTA label and URL from the home link`: duplo clique no link `Encomendar faca personalizada` abre os dois campos; editar e salvar chama `saveFields` com `{ custom_order_cta_label, custom_order_url }`.
- `edits footer link pair, email and social icon fields`: duplo clique em `site oficial da Amante da Picanha` mostra rótulo + URL do site; duplo clique em `carlao.a_oliveira@hotmail.com` mostra só e-mail; duplo clique no ícone do Instagram (link com `img alt="Instagram"`) mostra só `Instagram (URL https)`.
- `collection note appears once per collection when listings are present` / mapping cobre a chave `collection_note` mesmo com múltiplas coleções; sem anúncios a nota demonstrativa fixa não recebe `data-home-edit-field`.

- [ ] **Step 2: Rodar os testes e confirmar falha**

Run: `cd web && npm test -- src/pages/HomePage.test.jsx src/components/ListingCatalog.test.jsx`
Expected: FAIL (nenhum `data-home-edit-field`/editor ainda).

- [ ] **Step 3: Envolver os valores com `EditableText`**

Aplicar sem mudar tags/classes/estilos externos, colocando o `EditableText` (span por padrão) dentro dos elementos existentes:
- `Chapters`: `hero_eyebrow`, `hero_title_line1` e `hero_title_line2` separados no `h1`; em cada capítulo `*_eyebrow`, `*_title` e `*_body` (span dentro de `div.eyebrow`, `h2`, `p.d`); `scroll_cue` como `as="span"` dentro do botão.
- `Socials`: cada `<a>` vira `<EditableText as="a" field="social_*_url" href={...}>` mantendo o `<img>` filho e `alt`.
- `Collection`/`HomePage`: `titleField` para `featured_title`; `collection_note` no `<p>` da nota somente no ramo com anúncios (`EditableText field="collection_note" value={content.collection_note}`), mantendo a nota demonstrativa fixa no outro ramo.
- `Catalog`: `custom_order_title` dentro do `h2#custom-order-title`, `custom_order_body` dentro do `p`, CTA como `EditableText as="a" field="custom_order_cta_label" related={['custom_order_url']}` mantendo `href`, `target`, `rel`.
- `Footer`: `footer_brand` (dentro de `strong`), `footer_document`, `footer_about_prefix`, link `footer_about_link_label` com `related={['footer_about_url']}`, `footer_about_suffix`, `footer_contact_prefix`, link `footer_whatsapp_label` com `related={['footer_whatsapp_url']}`, `footer_contact_email_prefix`, link `footer_email` (`href={`mailto:${content.footer_email}`}`, campo único).

- [ ] **Step 4: Rodar os testes e confirmar sucesso**

Run: `cd web && npm test -- src/pages/HomePage.test.jsx src/components/ListingCatalog.test.jsx`
Expected: PASS (incluindo os testes públicos existentes e o mapeamento dos 39 campos).

- [ ] **Step 5: Commit local**

```bash
git add web/src/components/Chapters.jsx web/src/components/Socials.jsx web/src/components/Collection.jsx web/src/components/Catalog.jsx web/src/components/Footer.jsx web/src/pages/HomePage.jsx web/src/pages/HomePage.test.jsx
git commit -m "Liga edição inline aos textos da página inicial"
```

---

### Task 4: Integrar na rota `/` e remover a página administrativa

**Files:**
- Modify: `web/src/App.jsx`
- Modify: `web/src/components/AdminLayout.jsx`
- Modify: `web/src/pages/Management.jsx`
- Modify: `web/src/styles.css` (remover `.home-content-form*` sem uso)
- Delete: `web/src/pages/ManagementHomeContent.jsx`, `web/src/pages/ManagementHomeContent.test.jsx`
- Test: `web/src/pages/Management.test.jsx`, `web/src/App.test.jsx`

**Interfaces:**
- Consome `useAuth`, `useHomeContent('home', { canEdit })`, `HomeContentEditorProvider` e `HomePage`; `HomeRoute` é definido em `App.jsx` e renderizado como elemento da rota `/` dentro do `AuthProvider`.
- `HomeRoute` calcula `canEdit = authStatus === 'authenticated' && capabilities?.can_access_admin === true`, chama `useHomeContent('home', { canEdit })`, dispara `refresh({ quiet: true })` quando `canEdit && errorKind === 'anonymous'` e passa `onSessionExpired={() => refresh({ quiet: true })}` ao provider.
- Remove rota `/management/home`; endereço antigo cai no `*` → `/` existente.

- [ ] **Step 1: Escrever/ajustar os testes falhando de integração e remoção**

Em `App.test.jsx`:
- substituir o teste de redirecionamento anônimo de `/management/home` por `redirects /management/home to the home page`: `renderApp('/management/home')`, mock padrão 401 para conteúdo, e verificar que o heading nível 1 da home (texto padrão `Acessórios personalizados`) aparece e não há heading `Administração`.
- adicionar `loads managed content and shows the edit hint for administrators on the home page`: mock de `fetch` tratando `/api/categories/`, `/api/accounts/me/` (admin com `capabilities: { can_access_admin: true }`), `/api/content/home/` e `/api/management/content/home/` retornando `{ content: { ...DEFAULT_HOME_CONTENT, hero_eyebrow: 'Topo admin', version: 2, updated_at: null } }`; `renderApp('/')`; esperar `Topo admin` e `Duplo clique em um texto para editar.`; verificar chamada a `/api/management/content/home/`.
- manter os testes existentes de visitante usando `/api/content/home/`.

Em `Management.test.jsx`:
- remover mock/import/default de `homeContent`, a rota `/management/home` do helper e o teste `keeps the access gate on the home content route...`.
- no teste `renders the authorized panel...` afirmar `expect(screen.queryByRole('link', { name: 'Página inicial' })).not.toBeInTheDocument()`.

- [ ] **Step 2: Rodar os testes e confirmar falha**

Run: `cd web && npm test -- src/pages/Management.test.jsx src/App.test.jsx`
Expected: FAIL (rota/página antiga ainda existem; home ainda não integra provider).

- [ ] **Step 3: Implementar `HomeRoute`, remover menu/rota/página e CSS antigo**

- `App.jsx`: remover a chamada atual de `useHomeContent` do corpo de `App`; criar `HomeRoute` com os props atuais de `HomePage`; trocar o elemento da rota `/` por `<HomeRoute ... />`; remover a rota `/management/home`.
- `AdminLayout.jsx`: remover a função `HomeContentIcon` e o `<Link to="/management/home">Página inicial</Link>`.
- `Management.jsx`: remover import de `ManagementHomeContent`, `showHomeContent`, o ramo `'home'` do `section` e o ramo de renderização.
- Apagar `ManagementHomeContent.jsx` e `ManagementHomeContent.test.jsx` (via `rm`); remover de `styles.css` as regras `.home-content-form...`.

- [ ] **Step 4: Rodar os testes e confirmar sucesso**

Run: `cd web && npm test -- src/pages/Management.test.jsx src/App.test.jsx src/components/HomeContentEditor.test.jsx src/pages/HomePage.test.jsx src/hooks/useHomeContent.test.js`
Expected: PASS.

- [ ] **Step 5: Commit local**

```bash
git add web/src/App.jsx web/src/components/AdminLayout.jsx web/src/pages/Management.jsx web/src/styles.css web/src/pages/Management.test.jsx web/src/App.test.jsx
git rm web/src/pages/ManagementHomeContent.jsx web/src/pages/ManagementHomeContent.test.jsx
git commit -m "Remove página administrativa de conteúdo da home"
```

---

### Task 5: Verificação final e regressão

**Files:** nenhum novo; corrigir somente problemas encontrados.

- [ ] **Step 1: Rodar toda a suíte web, lint e build**

Run: `cd web && npm test && npm run lint && npm run build`
Expected: todos os testes PASS, lint sem erros, build concluído.

- [ ] **Step 2: Rodar regressão do backend de conteúdo**

Run em `api/` com o ambiente PostgreSQL isolado de `docs/superpowers/plans/2026-12-27-home-content.md`:
`POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55432 POSTGRES_USER=postgres POSTGRES_DB=amante_picanha DJANGO_SECRET_KEY=local-test-only DJANGO_DEBUG=true /tmp/opencode/amante_venv/bin/python manage.py test content --noinput`
Expected: PASS (API administrativa, PATCH parcial, autorização, conflito e CSRF inalterados).

- [ ] **Step 3: Conferir escopo e estado do git**

Run: `git status --short`
Expected: somente alterações de pagamentos preexistentes fora dos commits desta feature; nenhuma migração nova; nenhum arquivo de `ManagementHomeContent` restante.
