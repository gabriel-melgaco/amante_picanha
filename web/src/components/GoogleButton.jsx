import { useRef, useState } from 'react'
import { ENDPOINTS, ensureCsrfToken } from '../api/accounts.js'

export default function GoogleButton({
  enabled,
  process = 'login',
  label = 'Continuar com Google',
  disabled = false,
  onError,
}) {
  const formRef = useRef(null)
  const [pending, setPending] = useState(false)

  if (!enabled) return null

  const flow = process === 'connect' ? 'connect' : 'login'
  const callbackUrl = `${window.location.origin}/account/google/return/${flow}`

  async function handleSubmit(event) {
    event.preventDefault()
    if (pending || disabled) return

    setPending(true)
    const csrf = await ensureCsrfToken()
    if (!csrf.ok) {
      setPending(false)
      onError?.('Não foi possível iniciar o Google. Tente novamente.')
      return
    }

    const form = formRef.current
    form.elements.csrfmiddlewaretoken.value = csrf.token
    form.submit()
  }

  return (
    <form
      ref={formRef}
      className="google-form"
      method="post"
      action={ENDPOINTS.providerRedirect}
      onSubmit={handleSubmit}
    >
      <input type="hidden" name="provider" value="google" />
      <input type="hidden" name="process" value={flow} />
      <input
        type="hidden"
        name="callback_url"
        value={callbackUrl}
      />
      <input type="hidden" name="csrfmiddlewaretoken" defaultValue="" />
      <button
        className="google-submit"
        type="submit"
        disabled={pending || disabled}
        aria-busy={pending}
      >
        {pending ? 'Redirecionando…' : label}
      </button>
    </form>
  )
}
