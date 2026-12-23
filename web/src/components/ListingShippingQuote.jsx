import { useEffect, useId, useRef, useState } from 'react'
import { useAuth } from '../auth/useAuth.js'
import { fetchAddresses } from '../api/clients.js'
import { estimateShippingQuote } from '../api/shippingQuotes.js'
import { quoteErrorMessage } from '../lib/shippingQuoteMessages.js'
import { formatBRL } from '../lib/cart.js'
import { normalizePostalCode, postalCodeError } from '../lib/clientValidation.js'

function maskPostalCode(value) {
  const digits = String(value ?? '').replace(/\D/g, '').slice(0, 8)
  if (digits.length <= 5) return digits
  return `${digits.slice(0, 5)}-${digits.slice(5)}`
}

function formatPostalCode(value) {
  return maskPostalCode(value)
}

function addressLabel(address) {
  return `${address.label || 'Endereço'} — CEP ${formatPostalCode(address.postal_code)}`
}

export default function ListingShippingQuote({
  buildQuoteItem,
  itemKey,
  canCalculate,
}) {
  const auth = useAuth()
  const titleId = useId()
  const selectId = useId()
  const cepId = useId()
  const mounted = useRef(true)
  const requestEpoch = useRef(0)
  const requestController = useRef(null)
  const authenticated = (
    auth.status === 'authenticated'
    && auth.user?.id !== null
    && auth.user?.id !== undefined
    && !auth.verificationRequired
  )
  const userId = authenticated ? auth.user.id : null
  const [addresses, setAddresses] = useState({
    phase: authenticated ? 'loading' : 'idle',
    results: [],
  })
  const [selectedAddressId, setSelectedAddressId] = useState('')
  const [cepInput, setCepInput] = useState('')
  const [quote, setQuote] = useState({
    phase: 'idle',
    estimate: null,
    message: '',
  })

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      requestEpoch.current += 1
      requestController.current?.abort()
      requestController.current = null
    }
  }, [])

  useEffect(() => {
    if (!authenticated) {
      setAddresses({ phase: 'idle', results: [] })
      setSelectedAddressId('')
      return undefined
    }
    const controller = new AbortController()
    setAddresses({ phase: 'loading', results: [] })
    setSelectedAddressId('')
    fetchAddresses({ page: 1, pageSize: 100, signal: controller.signal }).then(
      result => {
        if (controller.signal.aborted) return
        if (result?.kind === 'ok' && Array.isArray(result.results) && result.results.length > 0) {
          setAddresses({ phase: 'ready', results: result.results })
          setSelectedAddressId(String(result.results[0].id))
          return
        }
        setAddresses({
          phase: result?.kind === 'ok' ? 'empty' : 'error',
          results: [],
        })
      },
      () => {
        if (!controller.signal.aborted) {
          setAddresses({ phase: 'error', results: [] })
        }
      },
    )
    return () => controller.abort()
  }, [authenticated, userId])

  useEffect(() => {
    requestEpoch.current += 1
    requestController.current?.abort()
    requestController.current = null
    setQuote({ phase: 'idle', estimate: null, message: '' })
  }, [itemKey, selectedAddressId, cepInput])

  const addressesLoading = authenticated && (
    addresses.phase === 'loading' || addresses.phase === 'idle'
  )
  const hasSavedAddress = (
    authenticated
    && addresses.phase === 'ready'
    && addresses.results.length > 0
  )
  const selectedAddress = hasSavedAddress
    ? addresses.results.find(address => String(address.id) === selectedAddressId) ?? null
    : null
  const cepValidation = postalCodeError(cepInput)
  const showCepError = !hasSavedAddress && cepInput.trim().length > 0 && Boolean(cepValidation)
  const calculationDisabled = (
    !canCalculate
    || quote.phase === 'loading'
    || addressesLoading
    || (hasSavedAddress ? !selectedAddress : Boolean(cepValidation))
  )

  async function handleSubmit(event) {
    event.preventDefault()
    if (calculationDisabled) return
    let postalCode
    if (hasSavedAddress) {
      if (!selectedAddress) return
      postalCode = normalizePostalCode(selectedAddress.postal_code)
    } else {
      if (postalCodeError(cepInput)) return
      postalCode = normalizePostalCode(cepInput)
    }
    const item = buildQuoteItem()
    if (!item) return

    const version = ++requestEpoch.current
    requestController.current?.abort()
    const controller = new AbortController()
    requestController.current = controller
    setQuote({ phase: 'loading', estimate: null, message: '' })

    let result
    try {
      result = await estimateShippingQuote(
        { postal_code: postalCode, items: [item] },
        { signal: controller.signal },
      )
    } catch {
      result = { kind: 'network', status: 0 }
    }
    if (!mounted.current || version !== requestEpoch.current) return
    requestController.current = null
    if (result?.kind === 'aborted') return
    if (result?.kind === 'ok') {
      setQuote({ phase: 'ready', estimate: result.estimate, message: '' })
      return
    }
    setQuote({
      phase: 'error',
      estimate: null,
      message: quoteErrorMessage(result),
    })
  }

  return (
    <section className="listing-shipping-quote" aria-labelledby={titleId}>
      <h2 id={titleId}>Calcular frete</h2>
      {addressesLoading && (
        <p className="account-pending" role="status">Carregando endereços…</p>
      )}
      {!addressesLoading && (
        <form className="listing-shipping-form" onSubmit={handleSubmit} noValidate>
          {hasSavedAddress ? (
            <div className="field">
              <label htmlFor={selectId}>Endereço salvo</label>
              <select
                id={selectId}
                value={selectedAddressId}
                onChange={event => setSelectedAddressId(event.target.value)}
                disabled={quote.phase === 'loading'}
              >
                {addresses.results.map(address => (
                  <option key={address.id} value={String(address.id)}>
                    {addressLabel(address)}
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <div className="field">
              <label htmlFor={cepId}>CEP</label>
              <input
                id={cepId}
                type="text"
                inputMode="numeric"
                autoComplete="postal-code"
                maxLength={9}
                value={cepInput}
                onChange={event => setCepInput(maskPostalCode(event.target.value))}
                disabled={quote.phase === 'loading'}
                aria-invalid={showCepError ? true : undefined}
              />
              {showCepError && (
                <p className="field-error" role="alert">{cepValidation}</p>
              )}
            </div>
          )}
          <div className="account-actions">
            <button
              className="account-submit"
              type="submit"
              disabled={calculationDisabled}
            >
              {quote.phase === 'loading' ? 'Calculando…' : 'Calcular frete'}
            </button>
          </div>
        </form>
      )}
      {quote.phase === 'loading' && (
        <p className="account-pending" role="status">Calculando frete…</p>
      )}
      {quote.phase === 'error' && (
        <p className="field-error" role="alert">{quote.message}</p>
      )}
      {quote.phase === 'ready' && quote.estimate && (
        <div className="listing-shipping-result" aria-live="polite">
          <p className="checkout-quote-subtotal">
            Frete estimado para CEP {formatPostalCode(quote.estimate.postal_code)}
          </p>
          <ul className="listing-shipping-options">
            {quote.estimate.options.map(option => (
              <li key={option.service_id}>
                <strong>{option.company_name} — {option.service_name}</strong>
                <span>
                  {formatBRL(option.custom_price)} · Prazo estimado:{' '}
                  {option.custom_delivery_time} dia(s)
                </span>
              </li>
            ))}
          </ul>
          <p className="field-hint">O frete será recalculado no checkout.</p>
        </div>
      )}
    </section>
  )
}
