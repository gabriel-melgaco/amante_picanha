import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchGoogleLink, markGooglePromptSeen } from '../api/accounts.js'
import { commonMessage } from '../auth/messages.js'
import { useAuth } from '../auth/useAuth.js'
import AuthAlert from './AuthAlert.jsx'
import GoogleButton from './GoogleButton.jsx'
import PasswordField from './PasswordField.jsx'

const initialState = {
  status: 'loading',
  linked: false,
  can_connect: false,
  prompt_required: false,
  reauthenticated: false,
}

export default function GoogleLink() {
  const { googleEnabled, reauthenticate } = useAuth()
  const [state, setState] = useState(initialState)
  const [showLinkFlow, setShowLinkFlow] = useState(false)
  const [password, setPassword] = useState('')
  const [alert, setAlert] = useState('')
  const [pending, setPending] = useState(false)
  const mounted = useRef(true)

  const applyResult = useCallback(result => {
    if (!mounted.current) return
    if (result.kind === 'ok') {
      setState({
        status: 'ready',
        linked: result.linked,
        can_connect: result.can_connect,
        prompt_required: result.prompt_required,
        reauthenticated: result.reauthenticated,
      })
      return
    }
    setState({ ...initialState, status: 'error' })
    setAlert(
      result.kind === 'anonymous'
        ? 'Sua sessão não está ativa. Entre novamente.'
        : commonMessage(result, 'Não foi possível verificar o vínculo do Google.'),
    )
  }, [])

  const load = useCallback(async () => {
    applyResult(await fetchGoogleLink())
  }, [applyResult])

  useEffect(() => {
    mounted.current = true
    if (googleEnabled) fetchGoogleLink().then(applyResult)
    return () => { mounted.current = false }
  }, [googleEnabled, applyResult])

  if (!googleEnabled) return null

  if (state.status === 'loading') {
    return <p className="account-pending" role="status">Verificando vínculo do Google…</p>
  }

  if (state.status === 'error') {
    return (
      <div className="account-google">
        <AuthAlert tone="error">{alert}</AuthAlert>
        <div className="account-actions">
          <button
            className="account-secondary"
            type="button"
            onClick={() => {
              setState({ ...initialState, status: 'loading' })
              load()
            }}
            disabled={pending}
          >
            Tentar de novo
          </button>
        </div>
      </div>
    )
  }

  if (state.linked) {
    return (
      <div className="account-google">
        <p className="account-google-status">
          <strong>Google vinculado</strong> a esta conta.
        </p>
        <p className="account-google-hint">
          A remoção do vínculo será disponibilizada em uma fase futura.
        </p>
      </div>
    )
  }

  if (!state.can_connect) return null

  async function handleDismiss() {
    if (pending) return
    setPending(true)
    setAlert('')
    const result = await markGooglePromptSeen()
    if (!mounted.current) return
    if (result.kind === 'ok') {
      applyResult(result)
    } else {
      setAlert(
        result.kind === 'unauthenticated'
          ? 'Sua sessão não está ativa. Entre novamente.'
          : commonMessage(result, 'Não foi possível salvar sua escolha. Tente novamente.'),
      )
    }
    setPending(false)
  }

  async function handleStartLink() {
    if (pending) return
    setShowLinkFlow(true)
    setPending(true)
    setAlert('')
    const result = await markGooglePromptSeen()
    if (!mounted.current) return
    if (result.kind === 'ok') {
      applyResult(result)
    } else if (result.kind === 'unauthenticated') {
      setAlert('Sua sessão não está ativa. Entre novamente.')
    }
    setPending(false)
  }

  async function handleReauthenticate(event) {
    event.preventDefault()
    if (pending) return
    setPending(true)
    setAlert('')
    const result = await reauthenticate({ password })
    if (!mounted.current) return

    if (result.kind === 'reauthenticated') {
      setPassword('')
      setState(current => ({ ...current, status: 'loading' }))
      await load()
      if (mounted.current) setPending(false)
      return
    }

    setAlert(
      result.kind === 'invalid'
        ? 'Senha não confere.'
        : result.kind === 'unauthenticated'
          ? 'Sua sessão não está ativa. Entre novamente.'
          : commonMessage(result, 'Não foi possível confirmar sua senha.'),
    )
    setPending(false)
  }

  if (state.prompt_required && !showLinkFlow) {
    return (
      <div className="account-google account-google-prompt">
        <h2 className="account-google-title">Vincular conta Google?</h2>
        <AuthAlert tone="error">{alert}</AuthAlert>
        <p className="account-google-hint">
          Sua conta usa um endereço Gmail. Você pode vincular o Google para
          entrar com um clique. Essa pergunta aparece apenas uma vez.
        </p>
        <div className="account-actions">
          <button
            className="account-submit"
            type="button"
            onClick={handleStartLink}
            disabled={pending}
          >
            {pending ? 'Preparando…' : 'Vincular Google'}
          </button>
          <button
            className="account-secondary"
            type="button"
            onClick={handleDismiss}
            disabled={pending}
          >
            {pending ? 'Salvando…' : 'Agora não'}
          </button>
        </div>
      </div>
    )
  }

  if (!showLinkFlow) {
    return (
      <div className="account-google">
        <AuthAlert tone="error">{alert}</AuthAlert>
        <p className="account-google-hint">
          Você pode vincular sua conta Google a esta conta Gmail.
        </p>
        <div className="account-actions">
          <button
            className="account-secondary"
            type="button"
            onClick={() => setShowLinkFlow(true)}
          >
            Vincular Google
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="account-google">
      <h2 className="account-google-title">Google</h2>
      <AuthAlert tone="error">{alert}</AuthAlert>
      {state.reauthenticated ? (
        <>
          <p className="account-google-hint">
            Confirme para vincular sua conta Google a esta conta local.
          </p>
          <GoogleButton
            enabled={googleEnabled}
            process="connect"
            label="Vincular Google"
            onError={setAlert}
          />
        </>
      ) : (
        <>
          <p className="account-google-hint">
            Confirme sua senha para vincular o Google. A vinculação exige uma
            reautenticação recente.
          </p>
          <form className="account-form account-form--compact" onSubmit={handleReauthenticate} noValidate>
            <PasswordField
              id="google-reauth-password"
              label="Senha"
              name="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={event => setPassword(event.target.value)}
            />
            <div className="account-actions">
              <button className="account-secondary" type="submit" disabled={pending}>
                {pending ? 'Confirmando…' : 'Confirmar senha'}
              </button>
            </div>
          </form>
        </>
      )}
    </div>
  )
}
