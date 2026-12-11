import { useEffect, useRef, useState } from 'react'
import { fetchReadiness } from '../api/clients.js'

const MISSING_LABELS = {
  account: 'conta ativa',
  profile: 'cadastro comercial',
  phone: 'telefone',
  address: 'endereço',
}

export default function ReadinessNote({ revision }) {
  const [state, setState] = useState({ phase: 'loading' })
  const [attempt, setAttempt] = useState(0)
  const epoch = useRef(0)

  useEffect(() => {
    const controller = new AbortController()
    const version = ++epoch.current
    fetchReadiness({ signal: controller.signal }).then(result => {
      if (version !== epoch.current) return
      if (result.kind === 'ok') {
        setState({
          phase: 'ready',
          ready: result.ready,
          missing: result.missing,
        })
      } else if (result.kind !== 'aborted') {
        setState({ phase: 'error' })
      }
    })
    return () => controller.abort()
  }, [revision, attempt])

  if (state.phase === 'loading') return null
  if (state.phase === 'error') {
    return (
      <p className="readiness-note" aria-live="polite">
        Não foi possível verificar as pendências para uma futura compra agora.{' '}
        <button
          className="account-inline"
          type="button"
          onClick={() => setAttempt(current => current + 1)}
        >
          Tentar de novo
        </button>
      </p>
    )
  }
  if (state.ready) {
    return (
      <p className="readiness-note" aria-live="polite">
        Dados para uma futura compra estão completos. Checkout, frete e
        pagamento ainda não estão disponíveis.
      </p>
    )
  }

  const labels = state.missing
    .map(item => MISSING_LABELS[item])
    .filter(Boolean)
  return (
    <p className="readiness-note" aria-live="polite">
      Para uma futura compra, ainda falta: {labels.length > 0 ? labels.join(', ') : 'concluir o cadastro'}.
      {' '}Isso não significa que o checkout já esteja disponível.
    </p>
  )
}
