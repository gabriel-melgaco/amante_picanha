# Painel lateral Minha conta — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Abrir um painel modal lateral de Minha conta pelo cabeçalho, com informações pessoais, endereços, pedidos em breve e sair, sem sair da página atual.

**Architecture:** `App` controla a abertura; `AccountPanel` é um `dialog` nativo que só monta conteúdo quando aberto e reaproveita `CustomerData`/`Addresses` por um modo `embedded` do `ClientPageLayout`. `Nav` vira botão com ícone para autenticado. Nenhuma API ou regra de gravação muda.

**Tech Stack:** React 19, react-router-dom 7, `<dialog>` nativo, CSS existente, Vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-12-account-panel-design.md`

## Global Constraints

- Rodar comandos em `web/`; suíte: `npm test`; lint: `npm run lint`; build: `npm run build`.
- Nenhuma alteração de backend, API, checkout, pedidos, pagamento, frete ou CEP.
- Preservar todas as rotas `/account/*`, login, recuperação, confirmação de e-mail e Google.
- Reutilizar `api/clients.js`, `clientValidation.js` e os fluxos da Fase 3; não duplicar regras nem criar APIs paralelas.
- Textos em português; "Meus pedidos" é item desabilitado com "Em breve", sem lista fictícia.
- Sem dependência nova. Ícone SVG inline.
- O usuário pediu um único commit ao final; não commitar por tarefa. Push em `develop` só no fim.

## Review Focus

- **Confirmação de identidade sobre o painel:** CPF/CNPJ em `IdentityDialog` deve continuar protegido, com o painel aberto atrás; Escape, fundo e `pending` não podem descartar o snapshot.
- **Sessão expirada ou logout:** conteúdo privado desmonta, painel fecha e nenhum dado do usuário anterior fica visível.
- **DOM duplicado:** painel e página não podem montar o mesmo fluxo ao mesmo tempo; ids/labels precisam ser únicos.
- **Foco e rolagem:** abrir foca o painel, fechar devolve o foco ao botão do cabeçalho e o fundo não rola enquanto aberto.
- **Dependência de endereços:** sem perfil comercial, "Dados para compra" troca a view do painel sem navegar; estados de incerteza existentes continuam iguais.

---

### Task 1: Modo `embedded` no ClientPageLayout

**Files:**
- Modify: `web/src/components/ClientPageLayout.jsx`
- Create: `web/src/components/ClientPageLayout.test.jsx`

**Interfaces:**
- Consumes: `AccountLayout`, `AuthAlert`, `Link`.
- Produces: `ClientPageLayout({ title, intro, view, error, onRetry, embedded = false, children })`. Em `embedded`, renderiza `<section className="account-panel-view" aria-labelledby={id}>`, título em `<h2>`, sem `<main>` e sem os links de rodapé; os estados não-`ready` continuam iguais.

- [ ] **Step 1: Escrever o teste que falha**

```jsx
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import ClientPageLayout from './ClientPageLayout.jsx'

function renderLayout(props = {}) {
  return render(
    <MemoryRouter>
      <ClientPageLayout title="Dados para compra" view="ready" {...props}>
        <p>Conteúdo</p>
      </ClientPageLayout>
    </MemoryRouter>,
  )
}

describe('ClientPageLayout', () => {
  it('keeps the page layout by default', () => {
    renderLayout()

    expect(screen.getByRole('main')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Dados para compra', level: 1 })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Voltar a Minha conta' }))
      .toHaveAttribute('href', '/account')
  })

  it('renders a compact section without page chrome when embedded', () => {
    renderLayout({ embedded: true })

    expect(screen.queryByRole('main')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Dados para compra', level: 2 })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Voltar a Minha conta' })).not.toBeInTheDocument()
    expect(screen.getByText('Conteúdo')).toBeInTheDocument()
  })

  it('keeps access states inside the embedded section', () => {
    renderLayout({ embedded: true, view: 'anonymous' })

    expect(screen.getByRole('link', { name: 'Entrar' })).toHaveAttribute('href', '/account/login')
    expect(screen.queryByRole('main')).not.toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `npm test -- src/components/ClientPageLayout.test.jsx`
Expected: o teste `embedded` falha porque ainda renderiza `<main>`, `<h1>` e os links de rodapé.

- [ ] **Step 3: Implementar**

Em `ClientPageLayout.jsx`, chamar `useId()` uma vez, montar `footer` e `body` sem `return` antecipado para `view === 'ready'` (`body = children` nesse caso) e escolher o contêiner:

```jsx
const titleId = useId()
const content = (
  <section className="account-panel-view" aria-labelledby={titleId}>
    <header className="account-header">
      <h2 id={titleId}>{title}</h2>
      {intro && <p className="account-intro">{intro}</p>}
    </header>
    {body}
  </section>
)

return embedded ? content : (
  <AccountLayout title={title} intro={intro} wide footer={footer}>{body}</AccountLayout>
)
```

- [ ] **Step 4: Rodar e ver passar**

Run: `npm test -- src/components/ClientPageLayout.test.jsx`
Expected: 3 testes passando.

---

### Task 2: CustomerData e Addresses embutíveis

**Files:**
- Modify: `web/src/pages/CustomerData.jsx`
- Modify: `web/src/pages/Addresses.jsx`
- Modify: `web/src/pages/CustomerData.test.jsx`
- Modify: `web/src/pages/Addresses.test.jsx`

**Interfaces:**
- Produces: `CustomerData({ embedded = false })`, `Addresses({ embedded = false, onOpenCustomer })`.
- `Addresses` embutido e sem perfil: botão "Dados para compra" chama `onOpenCustomer`; fora do painel continua o `Link` para `/account/customer`.

- [ ] **Step 1: Escrever os testes que falham**

Em `CustomerData.test.jsx`, fazer o helper aceitar props e adicionar:

```jsx
function renderCustomer(props = {}) {
  return render(
    <MemoryRouter initialEntries={['/account/customer']}>
      <Routes>
        <Route path="/account/customer" element={<CustomerData {...props} />} />
        {/* rotas existentes */}
      </Routes>
    </MemoryRouter>,
  )
}

it('drops page chrome when embedded', async () => {
  fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
  renderCustomer({ embedded: true })

  expect(await screen.findByRole('heading', { name: 'Dados para compra' })).toBeInTheDocument()
  expect(screen.queryByRole('main')).not.toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Voltar a Minha conta' })).not.toBeInTheDocument()
})
```

Em `Addresses.test.jsx`, fazer o helper aceitar props e adicionar:

```jsx
function renderAddresses(props = {}) {
  return render(
    <MemoryRouter initialEntries={['/account/addresses']}>
      <Routes>
        <Route path="/account/addresses" element={<Addresses {...props} />} />
        {/* rotas existentes */}
      </Routes>
    </MemoryRouter>,
  )
}

it('asks the panel to open customer data instead of navigating', async () => {
  fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: null })
  const onOpenCustomer = vi.fn()
  renderAddresses({ embedded: true, onOpenCustomer })

  const button = await screen.findByRole('button', { name: 'Dados para compra' })
  await userEvent.setup().click(button)

  expect(onOpenCustomer).toHaveBeenCalledTimes(1)
  expect(screen.queryByRole('link', { name: 'Dados para compra' })).not.toBeInTheDocument()
})
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `npm test -- src/pages/CustomerData.test.jsx src/pages/Addresses.test.jsx`
Expected: `embedded` ainda renderiza `<main>`/links e o aviso de endereços ainda é link.

- [ ] **Step 3: Implementar**

- `CustomerData`: assinatura com `embedded = false` e `<ClientPageLayout ... embedded={embedded}>`.
- `Addresses`: assinatura com `embedded = false, onOpenCustomer`, repassar `embedded` e trocar apenas o CTA de dependência:

```jsx
{embedded && onOpenCustomer ? (
  <button className="account-submit" type="button" onClick={onOpenCustomer}>
    Dados para compra
  </button>
) : (
  <Link className="account-submit account-submit--link" to="/account/customer">
    Dados para compra
  </Link>
)}
```

Nada mais dos fluxos muda.

- [ ] **Step 4: Rodar e ver passar**

Run: `npm test -- src/pages/CustomerData.test.jsx src/pages/Addresses.test.jsx`
Expected: todos passando, inclusive os testes existentes.

---

### Task 3: Cabeçalho com ícone e abertura do painel

**Files:**
- Modify: `web/src/components/Nav.jsx`
- Modify: `web/src/components/Nav.test.jsx`
- Modify: `web/src/styles.css`

**Interfaces:**
- Produces: `Nav({ onSearch, search, onOpenAccount })`. Autenticado: `<button id="account-nav" type="button" className="nav-auth" aria-label="Minha conta" aria-haspopup="dialog" aria-controls="account-panel" onClick={onOpenAccount}>`; anônimo: `Link` atual para `/account/login`. Ambos com ícone SVG `aria-hidden`.

- [ ] **Step 1: Escrever o teste que falha**

Substituir o teste de autenticado em `Nav.test.jsx`:

```jsx
it('opens the account panel for authenticated auth', async () => {
  authState = { status: 'authenticated' }
  const onOpenAccount = vi.fn()
  renderNav({ onOpenAccount })

  const button = screen.getByRole('button', { name: 'Minha conta' })
  expect(button).toHaveAttribute('aria-haspopup', 'dialog')
  expect(button).toHaveAttribute('aria-controls', 'account-panel')
  expect(button.querySelector('svg')).not.toBeNull()

  await userEvent.setup().click(button)
  expect(onOpenAccount).toHaveBeenCalledTimes(1)
})
```

Adicionar `import userEvent from '@testing-library/user-event'`. O teste anônimo continua esperando o link "Entrar".

- [ ] **Step 2: Rodar e ver falhar**

Run: `npm test -- src/components/Nav.test.jsx`
Expected: não existe botão "Minha conta"; só o link para `/account`.

- [ ] **Step 3: Implementar**

Adicionar o ícone:

```jsx
<svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
  <circle cx="12" cy="8" r="3.2" />
  <path d="M5.5 20c.8-3.4 3.2-5.2 6.5-5.2s5.7 1.8 6.5 5.2" />
</svg>
```

Trocar o `Link` autenticado pelo botão acima, mantendo os spans visuais (`aria-hidden`) e a classe `nav-auth`. Em `styles.css`, ajustar `.nav-auth` para aceitar botão:

```css
.nav-auth{display:inline-flex;align-items:center;gap:.4rem;border:0;background:none;font:inherit;cursor:pointer}
.nav-auth svg{flex:none}
```

- [ ] **Step 4: Rodar e ver passar**

Run: `npm test -- src/components/Nav.test.jsx`
Expected: 3 testes passando.

---

### Task 4: AccountPanel — menu, foco, fechamento, logout e sessão

**Files:**
- Create: `web/src/components/AccountPanel.jsx`
- Create: `web/src/components/AccountPanel.test.jsx`
- Modify: `web/src/App.jsx`
- Modify: `web/src/App.test.jsx`
- Modify: `web/src/styles.css`

**Interfaces:**
- Consumes: `useAuth`, `AuthAlert`, `commonMessage`, `CustomerData`, `Addresses` (subviews entram na Task 5).
- Produces: `AccountPanel({ open, onClose })`, `dialog#account-panel` com `aria-labelledby="account-panel-title"`.
- `App` mantém `const [accountOpen, setAccountOpen] = useState(false)`, passa `onOpenAccount` ao `Nav` e renderiza `<AccountPanel open={accountOpen} onClose={() => setAccountOpen(false)} />`.
- Conteúdo só é montado com `open === true`; o `<dialog>` em si permanece no DOM.

- [ ] **Step 1: Escrever os testes que falham**

Criar `AccountPanel.test.jsx` com mocks de `../auth/useAuth.js` e `../api/clients.js`, um `Harness` controlado, e os testes abaixo:

```jsx
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import AccountPanel from './AccountPanel.jsx'

let auth
vi.mock('../auth/useAuth.js', () => ({ useAuth: () => auth }))
vi.mock('../api/clients.js', () => ({
  confirmClientProfile: vi.fn(),
  createAddress: vi.fn(),
  fetchAddress: vi.fn(),
  fetchAddresses: vi.fn(),
  fetchClientProfile: vi.fn(),
  fetchReadiness: vi.fn(),
  updateAddress: vi.fn(),
  updateClientProfile: vi.fn(),
}))

import { fetchAddresses, fetchClientProfile, fetchReadiness } from '../api/clients.js'

function LocationProbe() {
  const { pathname } = useLocation()
  return <p data-testid="path">{pathname}</p>
}

function Harness({ initialPath = '/' }) {
  const [open, setOpen] = useState(false)
  return (
    <MemoryRouter initialEntries={[initialPath]}>
      <button type="button" onClick={() => setOpen(true)}>abrir conta</button>
      <LocationProbe />
      <AccountPanel open={open} onClose={() => setOpen(false)} />
    </MemoryRouter>
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  auth = {
    status: 'authenticated',
    user: { id: 1, email: 'ana@example.invalid', display_name: 'Ana Exemplo' },
    capabilities: {},
    verificationRequired: false,
    logout: vi.fn().mockResolvedValue({ kind: 'logged_out' }),
    refresh: vi.fn(),
  }
  fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: null })
  fetchAddresses.mockResolvedValue({
    kind: 'ok', status: 200, results: [], page: 1, pageSize: 20, hasMore: false,
  })
  fetchReadiness.mockResolvedValue({ kind: 'ok', status: 200, ready: false, missing: [] })
})

it('opens the menu without changing the route', async () => {
  render(<Harness />)
  await userEvent.setup().click(screen.getByRole('button', { name: 'abrir conta' }))

  const dialog = screen.getByRole('dialog', { name: 'Minha conta' })
  expect(screen.getByTestId('path')).toHaveTextContent('/')
  expect(within(dialog).getByRole('button', { name: 'Informações pessoais' })).toBeInTheDocument()
  expect(within(dialog).getByRole('button', { name: 'Meus endereços' })).toBeInTheDocument()
  expect(within(dialog).getByRole('button', { name: /Meus pedidos/ })).toBeDisabled()
  expect(within(dialog).getByText('Em breve')).toBeInTheDocument()
  expect(within(dialog).getByRole('button', { name: 'Sair' })).toBeInTheDocument()
})

it('closes on Fechar and restores focus to the opener', async () => {
  render(<Harness />)
  const opener = screen.getByRole('button', { name: 'abrir conta' })
  const user = userEvent.setup()

  await user.click(opener)
  await user.click(screen.getByRole('button', { name: 'Fechar' }))

  expect(screen.queryByRole('button', { name: 'Informações pessoais' })).not.toBeInTheDocument()
  expect(opener).toHaveFocus()
})

it('closes when the backdrop is clicked', async () => {
  render(<Harness />)
  await userEvent.setup().click(screen.getByRole('button', { name: 'abrir conta' }))

  fireEvent.click(screen.getByRole('dialog', { name: 'Minha conta' }), { clientX: 5, clientY: 5 })

  expect(screen.queryByRole('button', { name: 'Informações pessoais' })).not.toBeInTheDocument()
})

it('logs out, closes and returns to the catalog', async () => {
  render(<Harness initialPath="/account/addresses" />)
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'abrir conta' }))
  await user.click(screen.getByRole('button', { name: 'Sair' }))

  await waitFor(() => expect(screen.getByTestId('path')).toHaveTextContent('/'))
  expect(screen.queryByRole('button', { name: 'Informações pessoais' })).not.toBeInTheDocument()
})

it('shows logout failures without closing the panel', async () => {
  auth.logout.mockResolvedValue({ kind: 'network' })
  render(<Harness />)
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'abrir conta' }))
  await user.click(screen.getByRole('button', { name: 'Sair' }))

  expect(await screen.findByRole('alert')).toHaveTextContent(/não foi possível sair/i)
  expect(screen.getByRole('button', { name: 'Informações pessoais' })).toBeInTheDocument()
})

it('closes when the session stops being authenticated', async () => {
  const { rerender } = render(<Harness />)
  await userEvent.setup().click(screen.getByRole('button', { name: 'abrir conta' }))

  auth = { ...auth, status: 'anonymous', user: null }
  rerender(<Harness />)

  await waitFor(() => {
    expect(screen.queryByRole('button', { name: 'Informações pessoais' })).not.toBeInTheDocument()
  })
})

it('closes when the account changes', async () => {
  const { rerender } = render(<Harness />)
  await userEvent.setup().click(screen.getByRole('button', { name: 'abrir conta' }))

  auth = { ...auth, user: { ...auth.user, id: 2, email: 'bia@example.invalid' } }
  rerender(<Harness />)

  await waitFor(() => {
    expect(screen.queryByRole('button', { name: 'Informações pessoais' })).not.toBeInTheDocument()
  })
})
```

Adicionar em `App.test.jsx`:

```jsx
it('opens Minha conta from the header without leaving the catalog', async () => {
  const user = userEvent.setup()
  fetch.mockImplementation(async (url) => {
    if (url === '/api/accounts/me/') {
      return jsonResponse({
        user: { id: 1, email: 'ana@example.com', display_name: 'Ana' },
        capabilities: {},
      })
    }
    return jsonResponse({
      detail: 'Autenticação necessária.', code: 'authentication_required',
    }, 401)
  })
  renderApp('/')

  expect(await screen.findByText('Faca desossadeira')).toBeInTheDocument()
  await user.click(await screen.findByRole('button', { name: 'Minha conta' }))

  expect(screen.getByRole('dialog', { name: 'Minha conta' })).toBeInTheDocument()
  expect(screen.getByText('Faca desossadeira')).toBeInTheDocument()
})
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `npm test -- src/components/AccountPanel.test.jsx src/App.test.jsx`
Expected: `AccountPanel.jsx` não existe; o teste do App não encontra o botão "Minha conta".

- [ ] **Step 3: Implementar**

`AccountPanel.jsx`:

- Props `{ open, onClose }`; `useAuth()` para `status`, `user`, `logout`; `useNavigate()`.
- Estado `view` (`'menu'` por padrão), `pending`, `alert`; refs para o diálogo, botão Fechar, elemento que abriu, requisição e `onClose`.
- Efeito de montagem: registrar `'close'` no diálogo; no evento, chamar `onClose`, restaurar o foco salvo e limpar `view`/`alert`.
- Efeito `[open]`: ao abrir, guardar `document.activeElement`, chamar `showModal()` e focar o botão Fechar; ao fechar, chamar `dialog.close()` se ainda aberto.
- Efeito `[status, user?.id]`: se `status !== 'authenticated'`, fechar.
- Fechar (botão, fundo, Escape) usa `dialog.close()`; `onCancel` faz `preventDefault()` enquanto `pending`.
- Fundo: `onClick` só fecha se `event.target === dialog`, as coordenadas estiverem fora do `getBoundingClientRect()` e não houver `dialog.querySelector('dialog[open]')` (identidade) nem `pending`.
- Menu: nome/e-mail, botões Informações pessoais e Meus endereços, `<button type="button" className="account-panel-option" disabled>Meus pedidos <span>Em breve</span></button>`, e Sair.
- Logout: copiar a estrutura de `handleLogout` de `AccountHome` (abort, `pending`, `logged_out`, `ambiguous`, `commonMessage`); sucesso fecha e `navigate('/', { replace: true })`; falha mostra `AuthAlert`.
- Renderizar o conteúdo apenas quando `open`; o `<dialog id="account-panel" className="account-panel" aria-labelledby="account-panel-title" aria-modal="true">` fica sempre no DOM.

`App.jsx`: estado, `onOpenAccount` no `Nav`, `<AccountPanel>` depois das rotas (dentro de `AuthProvider`).

`styles.css`: drawer à direita, cabeçalho fixo, corpo com rolagem, backdrop escuro com `backdrop-filter: blur(4px)`, animação de entrada desligada em `prefers-reduced-motion` e trava de rolagem:

```css
#account-panel[open]{display:flex;flex-direction:column;margin:0 0 0 auto;width:min(32rem,100vw);max-width:none;height:100dvh;max-height:100dvh;padding:0;border:0;border-left:1px solid var(--line);background:linear-gradient(160deg,rgba(34,53,68,.99),rgba(21,34,46,1));color:var(--fg)}
#account-panel::backdrop{background:rgba(8,14,20,.62);backdrop-filter:blur(4px)}
html:has(#account-panel[open]){overflow:hidden}
```

- [ ] **Step 4: Rodar e ver passar**

Run: `npm test -- src/components/AccountPanel.test.jsx src/App.test.jsx`
Expected: todos passando; nenhum teste existente quebrado por conteúdo duplicado do painel.

- [ ] **Step 5: Revisar visualmente**

Run: `npm run build`
Expected: build sem erro. Se houver navegador disponível, conferir abertura pela direita, fundo embaçado, rolagem travada e o carrinho sem abrir por cima do painel (modal nativo); caso contrário, registrar como validação manual pendente.

---

### Task 5: Subviews, dependência de endereços e confirmação de identidade

**Files:**
- Modify: `web/src/components/AccountPanel.jsx`
- Modify: `web/src/components/AccountPanel.test.jsx`
- Modify: `web/src/styles.css`

**Interfaces:**
- Consumes: `CustomerData({ embedded })`, `Addresses({ embedded, onOpenCustomer })` da Task 2.
- Produces: views `personal` e `addresses`; `selectView(next)` aplica a regra de rota; "Voltar" retorna ao menu.

- [ ] **Step 1: Escrever os testes que falham**

Adicionar a `AccountPanel.test.jsx`:

```jsx
it('shows personal data inside the panel and goes back to the menu', async () => {
  render(<Harness />)
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'abrir conta' }))
  await user.click(screen.getByRole('button', { name: 'Informações pessoais' }))

  const dialog = screen.getByRole('dialog', { name: 'Minha conta' })
  expect(await within(dialog).findByRole('heading', { name: 'Dados para compra' })).toBeInTheDocument()
  expect(within(dialog).getByRole('button', { name: 'Revisar cadastro' })).toBeInTheDocument()

  await user.click(within(dialog).getByRole('button', { name: 'Voltar' }))
  expect(within(dialog).getByRole('button', { name: 'Informações pessoais' })).toBeInTheDocument()
})

it('shows the address book inside the panel', async () => {
  fetchClientProfile.mockResolvedValue({ kind: 'ok', status: 200, profile: PROFILE })
  render(<Harness />)
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'abrir conta' }))
  await user.click(screen.getByRole('button', { name: 'Meus endereços' }))

  const dialog = screen.getByRole('dialog', { name: 'Minha conta' })
  expect(await within(dialog).findByRole('heading', { name: 'Seus endereços' })).toBeInTheDocument()
  expect(within(dialog).getByText('Você ainda não tem endereços.')).toBeInTheDocument()
})

it('switches to personal data when addresses require a profile', async () => {
  render(<Harness />)
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'abrir conta' }))
  await user.click(screen.getByRole('button', { name: 'Meus endereços' }))
  await user.click(await screen.findByRole('button', { name: 'Dados para compra' }))

  expect(await screen.findByRole('heading', { name: 'Dados para compra', level: 2 })).toBeInTheDocument()
  expect(screen.getByTestId('path')).toHaveTextContent('/')
})

it('closes instead of duplicating the page already open', async () => {
  render(<Harness initialPath="/account/addresses" />)
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'abrir conta' }))
  await user.click(screen.getByRole('button', { name: 'Meus endereços' }))

  expect(screen.queryByRole('button', { name: 'Informações pessoais' })).not.toBeInTheDocument()
  expect(screen.getByTestId('path')).toHaveTextContent('/account/addresses')
})

it('keeps the panel open while identity confirmation is showing', async () => {
  render(<Harness />)
  const user = userEvent.setup()
  await user.click(screen.getByRole('button', { name: 'abrir conta' }))
  await user.click(screen.getByRole('button', { name: 'Informações pessoais' }))

  const dialog = screen.getByRole('dialog', { name: 'Minha conta' })
  await user.type(within(dialog).getByLabelText('Nome completo'), 'Ana Exemplo')
  await user.type(within(dialog).getByLabelText('CPF'), '529.982.247-25')
  await user.type(within(dialog).getByLabelText('Telefone com DDD'), '(11) 91234-5678')
  await user.click(within(dialog).getByRole('button', { name: 'Revisar cadastro' }))

  expect(await screen.findByRole('dialog', { name: 'Confira seu cadastro' })).toBeInTheDocument()
  fireEvent.click(dialog, { clientX: 5, clientY: 5 })
  expect(screen.getByRole('dialog', { name: 'Minha conta' })).toBeInTheDocument()
})
```

Definir `PROFILE` no topo do teste com o mesmo formato de `CustomerData.test.jsx`.

- [ ] **Step 2: Rodar e ver falhar**

Run: `npm test -- src/components/AccountPanel.test.jsx`
Expected: os botões do menu ainda não trocam de view; não há "Voltar".

- [ ] **Step 3: Implementar**

- `selectView(next)`: se `(next === 'personal' && pathname === '/account/customer')` ou `(next === 'addresses' && pathname === '/account/addresses')`, fechar o painel e retornar; senão `setView(next)`.
- `personal`: `<CustomerData embedded />`; `addresses`: `<Addresses embedded onOpenCustomer={() => selectView('personal')} />`.
- Cabeçalho da subview: botão "Voltar" (setView('menu')); o botão Fechar continua.
- Voltar/close resetam alerta e view (o evento `close` já limpa).
- O handler de fundo ignora clique se `dialog.querySelector('dialog[open]')` existir. O `IdentityDialog` já cuida do próprio `pending`.

`styles.css`: `.account-panel-view` compacto (padding, `h2` menor, intro menor), `.account-panel-option` como linha/botão de menu e área rolável do corpo.

- [ ] **Step 4: Rodar e ver passar**

Run: `npm test -- src/components/AccountPanel.test.jsx`
Expected: todos os testes do painel passando.

---

### Task 6: Regressão, revisão e entrega

**Files:**
- Modify: nenhum, salvo correções encontradas.
- Commit: código, testes, `docs/superpowers/specs/2026-12-12-account-panel-design.md` e este plano.

- [ ] **Step 1: Rodar a suíte completa**

Run: `npm test`
Expected: todos os arquivos/testes passando (baseline: 28 arquivos, 246 testes).

- [ ] **Step 2: Lint e build**

Run: `npm run lint`
Expected: sem erros.

Run: `npm run build`
Expected: build concluído.

- [ ] **Step 3: Revisar o diff**

Run: `git status --short` e `git diff --stat`
Expected: apenas arquivos do painel, testes, `styles.css`, `App.jsx`, `Nav.jsx`, `ClientPageLayout.jsx`, páginas e docs; nenhum backend.

- [ ] **Step 4: Commit único**

```bash
git add web/src docs/superpowers/specs/2026-12-12-account-panel-design.md docs/superpowers/plans/2026-12-12-account-panel.md
git commit -m "feat(web): add account side panel"
```

- [ ] **Step 5: Push em develop**

```bash
git push origin develop
```

Expected: push aceito. Se rejeitado, não usar `--force`; reportar o estado.
