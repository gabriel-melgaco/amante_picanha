import { useEffect, useState } from 'react'
import {
  Link,
  useLocation,
  useNavigate,
  useSearchParams,
} from 'react-router-dom'
import {
  clearCsrfToken,
  ensureCsrfToken,
  fetchGoogleLink,
} from '../api/accounts.js'
import { googleReturnMessage } from '../auth/googleMessages.js'
import { useAuth } from '../auth/useAuth.js'
import {
  precheckoutDestination,
  precheckoutState,
} from '../lib/precheckoutIntent.js'
import AccountLayout from '../components/AccountLayout.jsx'
import AuthAlert from '../components/AuthAlert.jsx'

export default function GoogleReturn({ flow = 'login' }) {
  const { refresh } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [searchParams] = useSearchParams()
  const [state, setState] = useState({ status: 'loading', message: '' })

  const error = searchParams.get('error')
  const errorProcess = searchParams.get('error_process')
  const effectiveFlow = errorProcess === 'connect' ? 'connect' : flow

  useEffect(() => {
    let active = true

    async function confirm() {
      const me = await refresh({ quiet: true })
      if (!active) return

      if (error) {
        setState({
          status: 'error',
          message: googleReturnMessage(error),
        })
        return
      }

      if (me.status !== 'authenticated') {
        setState({
          status: 'error',
          message: 'Não foi possível confirmar sua sessão. Entre novamente.',
        })
        return
      }

      clearCsrfToken()
      await ensureCsrfToken({ force: true })
      if (!active) return

      if (effectiveFlow === 'connect') {
        const link = await fetchGoogleLink()
        if (!active) return
        if (link.kind === 'ok' && link.linked) {
          setState({
            status: 'success',
            message: 'Google vinculado a esta conta.',
          })
        } else {
          setState({
            status: 'error',
            message: 'Não foi possível confirmar o vínculo do Google. Tente novamente.',
          })
        }
        return
      }

      navigate(precheckoutDestination(location), { replace: true })
    }

    confirm()
    return () => { active = false }
  }, [error, effectiveFlow, location, navigate, refresh])

  if (state.status === 'loading') {
    return (
      <AccountLayout title="Concluindo entrada">
        <p className="account-pending" role="status">
          Confirmando sua sessão…
        </p>
      </AccountLayout>
    )
  }

  return (
    <AccountLayout
      title={state.status === 'success' ? 'Tudo certo' : 'Entrada com Google'}
      footer={state.status === 'error' ? (
        <p>
          <Link
            className="account-link"
            to="/account/login"
            state={precheckoutState(location)}
          >
            Entrar com senha
          </Link>
          {' · '}
          <Link className="account-link" to="/account">Minha conta</Link>
          {' · '}
          <Link className="account-link" to="/pre-checkout">
            Continuar para o pré-checkout
          </Link>
        </p>
      ) : (
        <p>
          <Link className="account-link" to="/account">Minha conta</Link>
          {' · '}
          <Link className="account-link" to="/pre-checkout">
            Continuar para o pré-checkout
          </Link>
        </p>
      )}
    >
      <AuthAlert tone={state.status === 'error' ? 'error' : 'success'} autoFocus>
        {state.message}
      </AuthAlert>
    </AccountLayout>
  )
}
