import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import AccountLayout from './AccountLayout.jsx'
import AuthAlert from './AuthAlert.jsx'

const ERROR_MESSAGES = {
  network: 'Não foi possível conectar. Verifique sua internet e tente de novo.',
  timeout: 'A conexão demorou demais. Tente novamente.',
  server: 'O serviço está instável. Tente novamente em instantes.',
  forbidden: 'Acesso não autorizado a estes dados.',
  not_found: 'Cadastro não encontrado.',
  invalid_response: 'O serviço respondeu de forma inesperada. Tente novamente.',
}

export default function ClientPageLayout({
  title,
  intro,
  view,
  error,
  onRetry,
  children,
  before,
  authState,
  onAuthIntent,
  embedded = false,
}) {
  const [pending, setPending] = useState(false)
  const mounted = useRef(true)
  const titleId = useId()

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  async function handleRetry() {
    if (pending) return
    setPending(true)
    await onRetry?.()
    if (mounted.current) setPending(false)
  }

  let body
  if (view === 'ready') {
    body = children
  } else if (view === 'auth-loading' || view === 'loading') {
    body = (
      <p className="account-pending" role="status">
        {view === 'auth-loading' ? 'Carregando sua conta…' : 'Carregando seus dados comerciais…'}
      </p>
    )
  } else if (view === 'anonymous') {
    body = (
      <p className="account-pending">
        Entre para acessar seus dados de compra.{' '}
        <Link
          className="account-link"
          to="/account/login"
          state={authState}
          onClick={onAuthIntent}
        >
          Entrar
        </Link>
        {' · '}
        <Link
          className="account-link"
          to="/account/signup"
          state={authState}
          onClick={onAuthIntent}
        >
          Criar conta
        </Link>
      </p>
    )
  } else if (view === 'verification') {
    body = (
      <p className="account-pending">
        Confirme seu e-mail para continuar.{' '}
        <Link
          className="account-link"
          to="/account/verify-email"
          state={authState}
          onClick={onAuthIntent}
        >
          Ver instruções de confirmação
        </Link>
      </p>
    )
  } else if (view === 'auth-unavailable') {
    body = (
      <>
        <AuthAlert tone="error" autoFocus>
          A autenticação está indisponível no momento. O catálogo continua disponível.
        </AuthAlert>
        <div className="account-actions">
          <button className="account-submit" type="button" onClick={handleRetry} disabled={pending}>
            {pending ? 'Tentando…' : 'Tentar de novo'}
          </button>
        </div>
      </>
    )
  } else if (view === 'inactive') {
    body = (
      <AuthAlert tone="error" autoFocus>
        Esta conta está inativa. Não é possível acessar os dados de compra.
      </AuthAlert>
    )
  } else if (view === 'disabled') {
    body = (
      <>
        <AuthAlert tone="error" autoFocus>
          O serviço de cadastro está indisponível no momento. Você pode continuar navegando pelo catálogo.
        </AuthAlert>
        <div className="account-actions">
          <button className="account-submit" type="button" onClick={handleRetry} disabled={pending}>
            {pending ? 'Tentando…' : 'Tentar de novo'}
          </button>
        </div>
      </>
    )
  } else if (view === 'csrf') {
    body = (
      <>
        <AuthAlert tone="error" autoFocus>
          Sua sessão de segurança expirou. Recarregue a página e tente de novo.
        </AuthAlert>
        <div className="account-actions">
          <button className="account-submit" type="button" onClick={handleRetry} disabled={pending}>
            {pending ? 'Tentando…' : 'Tentar de novo'}
          </button>
        </div>
      </>
    )
  } else {
    body = (
      <>
        <AuthAlert tone="error" autoFocus>
          {ERROR_MESSAGES[error?.kind] ?? 'Não foi possível carregar seus dados comerciais.'}
        </AuthAlert>
        <div className="account-actions">
          <button className="account-submit" type="button" onClick={handleRetry} disabled={pending}>
            {pending ? 'Tentando…' : 'Tentar de novo'}
          </button>
        </div>
      </>
    )
  }

  if (embedded) {
    return (
      <section className="account-panel-view" aria-labelledby={titleId}>
        <header className="account-header">
          <h2 id={titleId}>{title}</h2>
          {intro && <p className="account-intro">{intro}</p>}
        </header>
        {before}
        {body}
      </section>
    )
  }

  return (
    <AccountLayout
      title={title}
      intro={intro}
      wide
      footer={(
        <p>
          <Link className="account-link" to="/account">Voltar a Minha conta</Link>
          {' · '}
          <Link className="account-link" to="/">Catálogo</Link>
        </p>
      )}
    >
      {before}
      {body}
    </AccountLayout>
  )
}
