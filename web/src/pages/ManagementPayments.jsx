import { useEffect, useId, useRef, useState } from 'react'
import { useAuth } from '../auth/useAuth.js'
import {
  fetchManagedPaymentAttempts,
  fetchManagedPaymentIncidents,
  fetchManagedPaymentSettings,
  updateManagedPaymentSettings,
} from '../api/payments.js'
import { formatBRL } from '../lib/cart.js'
import AuthAlert from '../components/AuthAlert.jsx'
import { adminErrorMessage } from '../components/managementMessages.js'

const RATE_PATTERN = /^(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,4})?$/

function formatDateTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('pt-BR', {
    dateStyle: 'short',
    timeStyle: 'short',
  })
}

function formatRate(value) {
  if (!value) return '—'
  const parsed = Number(value)
  if (!Number.isFinite(parsed)) return value
  return parsed.toLocaleString('pt-BR', {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
  })
}

function settingsToForm(settings) {
  const max = settings.max_installments
  const rates = {}
  for (let number = 1; number <= max; number += 1) {
    const row = settings.rates.find(item => item.installments === number)
    rates[number] = row ? row.rate_percent : ''
  }
  return {
    card_enabled: settings.card_enabled,
    pix_enabled: settings.pix_enabled,
    max_installments: String(max),
    seller_absorbs_installments: settings.seller_absorbs_installments,
    rates,
    version: settings.version,
  }
}

function validateForm(form) {
  const errors = {}
  if (!/^\d{1,2}$/.test(form.max_installments)) {
    errors.max_installments = 'Informe um inteiro entre 0 e 36.'
  } else {
    const max = Number(form.max_installments)
    if (max < 0 || max > 36) {
      errors.max_installments = 'Informe um inteiro entre 0 e 36.'
    } else if (form.card_enabled && max < 1) {
      errors.max_installments = 'Habilite cartão somente com pelo menos 1 parcela.'
    } else if (max > 0) {
      for (let number = 1; number <= max; number += 1) {
        const value = String(form.rates[number] ?? '').trim()
        if (!RATE_PATTERN.test(value)) {
          errors.rates = `Informe a taxa da parcela ${number}x entre 0 e 100 (até 4 casas).`
          break
        }
        const parsed = Number(value)
        if (!Number.isFinite(parsed) || parsed < 0 || parsed > 100) {
          errors.rates = `Informe a taxa da parcela ${number}x entre 0 e 100.`
          break
        }
      }
    } else if (form.rates && Object.values(form.rates).some(value => String(value).trim())) {
      errors.rates = 'Remova as taxas quando o máximo de parcelas for zero.'
    }
  }
  return errors
}

export default function ManagementPayments() {
  const { refresh } = useAuth()
  const maxId = useId()
  const [settings, setSettings] = useState({ phase: 'loading', value: null, error: null })
  const [form, setForm] = useState(null)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const [saveNotice, setSaveNotice] = useState('')
  const [attempts, setAttempts] = useState({
    phase: 'loading',
    results: [],
    page: 1,
    pages: 0,
    error: null,
  })
  const [attemptPage, setAttemptPage] = useState(1)
  const [attemptFilter, setAttemptFilter] = useState('')
  const [incidents, setIncidents] = useState({
    phase: 'loading',
    results: [],
    page: 1,
    pages: 0,
    error: null,
  })
  const [incidentPage, setIncidentPage] = useState(1)
  const [incidentFilter, setIncidentFilter] = useState('open')
  const [reloadKey, setReloadKey] = useState(0)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    setSettings(current => ({ ...current, phase: 'loading', error: null }))
    fetchManagedPaymentSettings({ signal: controller.signal }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        if (result.kind === 'ok') {
          setSettings({ phase: 'ready', value: result.settings, error: null })
          setForm(settingsToForm(result.settings))
          return
        }
        if (result.kind === 'anonymous') refresh({ quiet: true })
        setSettings({ phase: 'error', value: null, error: result })
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setSettings({ phase: 'error', value: null, error: { kind: 'network' } })
      },
    )
    return () => controller.abort()
  }, [reloadKey, refresh])

  useEffect(() => {
    const controller = new AbortController()
    setAttempts(current => ({ ...current, phase: 'loading', error: null }))
    fetchManagedPaymentAttempts({
      page: attemptPage,
      pageSize: 20,
      status: attemptFilter,
      signal: controller.signal,
    }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        if (result.kind === 'ok') {
          setAttempts({
            phase: 'ready',
            results: result.results,
            page: result.page,
            pages: result.pages,
            error: null,
          })
          return
        }
        if (result.kind === 'anonymous') refresh({ quiet: true })
        setAttempts({ phase: 'error', results: [], page: 1, pages: 0, error: result })
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setAttempts({
          phase: 'error',
          results: [],
          page: 1,
          pages: 0,
          error: { kind: 'network' },
        })
      },
    )
    return () => controller.abort()
  }, [attemptPage, attemptFilter, reloadKey, refresh])

  useEffect(() => {
    const controller = new AbortController()
    setIncidents(current => ({ ...current, phase: 'loading', error: null }))
    fetchManagedPaymentIncidents({
      page: incidentPage,
      pageSize: 20,
      status: incidentFilter,
      signal: controller.signal,
    }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        if (result.kind === 'ok') {
          setIncidents({
            phase: 'ready',
            results: result.results,
            page: result.page,
            pages: result.pages,
            error: null,
          })
          return
        }
        if (result.kind === 'anonymous') refresh({ quiet: true })
        setIncidents({ phase: 'error', results: [], page: 1, pages: 0, error: result })
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setIncidents({
          phase: 'error',
          results: [],
          page: 1,
          pages: 0,
          error: { kind: 'network' },
        })
      },
    )
    return () => controller.abort()
  }, [incidentPage, incidentFilter, reloadKey, refresh])

  function changeMax(raw) {
    setForm(current => {
      if (!current) return current
      return {
        ...current,
        max_installments: /^\d{0,2}$/.test(raw)
          ? raw
          : current.max_installments,
        rates: { ...current.rates },
      }
    })
    setSaveError('')
    setSaveNotice('')
  }

  async function saveSettings(event) {
    event.preventDefault()
    if (!form || saving) return
    const errors = validateForm(form)
    if (Object.keys(errors).length > 0) {
      setSaveError(Object.values(errors)[0])
      setSaveNotice('')
      return
    }
    const max = Number(form.max_installments)
    const rates = []
    for (let number = 1; number <= max; number += 1) {
      rates.push({
        installments: number,
        rate_percent: String(form.rates[number] ?? '').trim(),
      })
    }
    setSaving(true)
    setSaveError('')
    setSaveNotice('')
    let result
    try {
      result = await updateManagedPaymentSettings({
        expected_version: form.version,
        card_enabled: form.card_enabled,
        pix_enabled: form.pix_enabled,
        max_installments: max,
        seller_absorbs_installments: form.seller_absorbs_installments,
        rates,
      })
    } catch {
      result = { kind: 'network', status: 0 }
    }
    if (!mounted.current) return
    setSaving(false)
    if (result.kind === 'ok') {
      setSettings({ phase: 'ready', value: result.settings, error: null })
      setForm(settingsToForm(result.settings))
      setSaveNotice('Configurações de pagamento salvas.')
      return
    }
    if (result.kind === 'settings_conflict') {
      setSaveError('As configurações mudaram em outra sessão. Recarregue antes de salvar.')
      setReloadKey(value => value + 1)
      return
    }
    if (result.kind === 'validation' && result.fields) {
      const first = Object.values(result.fields).flat().find(Boolean)
      setSaveError(first || 'Dados inválidos.')
      return
    }
    setSaveError(
      result.kind === 'denied'
        ? adminErrorMessage('denied')
        : result.kind === 'network' || result.kind === 'timeout'
          ? 'Não foi possível conectar ao serviço de pagamentos.'
          : 'Não foi possível salvar as configurações de pagamento.',
    )
  }

  return (
    <section className="account-section admin-payments" aria-labelledby="payments-admin-title">
      <div className="account-toolbar">
        <h2 id="payments-admin-title">Pagamentos</h2>
        <button
          className="account-secondary"
          type="button"
          onClick={() => setReloadKey(value => value + 1)}
        >
          Recarregar
        </button>
      </div>

      <section aria-labelledby="payment-settings-title">
        <h3 id="payment-settings-title">Regras comerciais</h3>
        {settings.phase === 'loading' && (
          <p className="account-pending" role="status">Carregando configurações…</p>
        )}
        {settings.phase === 'error' && (
          <AuthAlert tone="error" autoFocus>
            Não foi possível carregar as configurações de pagamento.
          </AuthAlert>
        )}
        {settings.phase === 'ready' && form && (
          <form className="payment-settings-form" onSubmit={saveSettings}>
            <label className="payment-toggle">
              <input
                type="checkbox"
                checked={form.card_enabled}
                onChange={event => setForm({ ...form, card_enabled: event.target.checked })}
              />
              <span>Habilitar cartão de crédito</span>
            </label>
            <label className="payment-toggle">
              <input
                type="checkbox"
                checked={form.pix_enabled}
                onChange={event => setForm({ ...form, pix_enabled: event.target.checked })}
              />
              <span>Habilitar Pix</span>
            </label>
            <label className="payment-toggle">
              <input
                type="checkbox"
                checked={form.seller_absorbs_installments}
                onChange={event => setForm({
                  ...form,
                  seller_absorbs_installments: event.target.checked,
                })}
              />
              <span>
                Confirmo que a conta Mercado Pago desta loja absorve os juros de
                parcelamento (sem cobrança extra ao comprador). Sem esta confirmação,
                parcelas acima de 1x ficam bloqueadas.
              </span>
            </label>
            <div className="payment-field">
              <label htmlFor={maxId}>Máximo de parcelas (0 a 36)</label>
              <input
                id={maxId}
                type="text"
                inputMode="numeric"
                value={form.max_installments}
                onChange={event => changeMax(event.target.value)}
              />
            </div>
            {Number(form.max_installments) > 0 && (
              <fieldset className="payment-rates">
                <legend>Taxa percentual por parcela</legend>
                {Array.from({ length: Number(form.max_installments) }, (_, index) => index + 1).map(number => (
                  <label key={number} className="payment-rate-row">
                    <span>{number}x</span>
                    <input
                      type="text"
                      inputMode="decimal"
                      aria-label={`Taxa da parcela ${number}x`}
                      value={form.rates[number] ?? ''}
                      onChange={event => setForm({
                        ...form,
                        rates: { ...form.rates, [number]: event.target.value },
                      })}
                      placeholder="0.00"
                    />
                    <span>%</span>
                  </label>
                ))}
              </fieldset>
            )}
            {saveError && <AuthAlert tone="error" autoFocus>{saveError}</AuthAlert>}
            {saveNotice && <AuthAlert tone="info">{saveNotice}</AuthAlert>}
            <div className="account-actions">
              <button className="account-submit" type="submit" disabled={saving}>
                {saving ? 'Salvando…' : 'Salvar configurações'}
              </button>
              <span className="order-detail-meta">Versão {form.version}</span>
            </div>
          </form>
        )}
      </section>

      <section aria-labelledby="payment-attempts-title">
        <div className="account-toolbar">
          <h3 id="payment-attempts-title">Tentativas de pagamento</h3>
          <label>
            Status{' '}
            <select
              value={attemptFilter}
              onChange={event => {
                setAttemptPage(1)
                setAttemptFilter(event.target.value)
              }}
            >
              <option value="">Todos</option>
              <option value="preparing">Preparando</option>
              <option value="pending">Pendente</option>
              <option value="action_required">Ação necessária</option>
              <option value="approved">Aprovado</option>
              <option value="declined">Recusado</option>
              <option value="cancelled">Cancelado</option>
              <option value="expired">Expirado</option>
              <option value="uncertain">Inconclusivo</option>
            </select>
          </label>
        </div>
        {attempts.phase === 'loading' && (
          <p className="account-pending" role="status">Carregando tentativas…</p>
        )}
        {attempts.phase === 'error' && (
          <AuthAlert tone="error">Não foi possível carregar as tentativas.</AuthAlert>
        )}
        {attempts.phase === 'ready' && attempts.results.length === 0 && (
          <p className="account-pending">Nenhuma tentativa encontrada.</p>
        )}
        {attempts.phase === 'ready' && attempts.results.length > 0 && (
          <>
            <ul className="orders-list payments-attempts-list">
              {attempts.results.map(item => (
                <li key={item.attempt_id} className="order-card">
                  <header className="order-card-header">
                    <h4>{item.method === 'pix' ? 'Pix' : 'Cartão'} · Pedido {item.order_id.slice(0, 8)}</h4>
                    <span className={`order-status order-status--${item.status === 'approved' ? 'paid' : 'expired'}`}>
                      {item.status_label}
                    </span>
                  </header>
                  <p className="order-card-total">
                    Total <strong>{formatBRL(item.total_amount)}</strong> · {item.installments}x ·
                    Taxa {formatRate(item.rate_percent)}% · Acréscimo {formatBRL(item.surcharge_amount)}
                  </p>
                  <p className="order-card-meta">
                    {item.environment} · Criado em {formatDateTime(item.created_at)}
                    {item.failure_code && <> · Código {item.failure_code}</>}
                  </p>
                </li>
              ))}
            </ul>
            {attempts.pages > 1 && (
              <nav className="orders-pagination" aria-label="Paginação de tentativas">
                <button
                  className="account-secondary"
                  type="button"
                  disabled={attemptPage <= 1}
                  onClick={() => setAttemptPage(value => Math.max(1, value - 1))}
                >
                  Anterior
                </button>
                <span>Página {attemptPage} de {attempts.pages}</span>
                <button
                  className="account-secondary"
                  type="button"
                  disabled={attemptPage >= attempts.pages}
                  onClick={() => setAttemptPage(value => value + 1)}
                >
                  Próxima
                </button>
              </nav>
            )}
          </>
        )}
      </section>

      <section aria-labelledby="payment-incidents-title">
        <div className="account-toolbar">
          <h3 id="payment-incidents-title">Incidentes financeiros</h3>
          <label>
            Status{' '}
            <select
              value={incidentFilter}
              onChange={event => {
                setIncidentPage(1)
                setIncidentFilter(event.target.value)
              }}
            >
              <option value="open">Abertos</option>
              <option value="resolved">Resolvidos</option>
              <option value="">Todos</option>
            </select>
          </label>
        </div>
        {incidents.phase === 'loading' && (
          <p className="account-pending" role="status">Carregando incidentes…</p>
        )}
        {incidents.phase === 'error' && (
          <AuthAlert tone="error">Não foi possível carregar os incidentes.</AuthAlert>
        )}
        {incidents.phase === 'ready' && incidents.results.length === 0 && (
          <p className="account-pending">Nenhum incidente encontrado.</p>
        )}
        {incidents.phase === 'ready' && incidents.results.length > 0 && (
          <>
            <ul className="orders-list payments-incidents-list">
              {incidents.results.map(item => (
                <li key={item.incident_id} className="order-card">
                  <header className="order-card-header">
                    <h4>{item.kind} · Pedido {item.order_id.slice(0, 8)}</h4>
                    <span className="order-status order-status--cancelled">
                      {item.status_label}
                    </span>
                  </header>
                  <p className="order-card-meta">
                    Código {item.detail_code} · Criado em {formatDateTime(item.created_at)}
                    {item.attempt_id && <> · Tentativa {item.attempt_id.slice(0, 8)}</>}
                  </p>
                </li>
              ))}
            </ul>
            {incidents.pages > 1 && (
              <nav className="orders-pagination" aria-label="Paginação de incidentes">
                <button
                  className="account-secondary"
                  type="button"
                  disabled={incidentPage <= 1}
                  onClick={() => setIncidentPage(value => Math.max(1, value - 1))}
                >
                  Anterior
                </button>
                <span>Página {incidentPage} de {incidents.pages}</span>
                <button
                  className="account-secondary"
                  type="button"
                  disabled={incidentPage >= incidents.pages}
                  onClick={() => setIncidentPage(value => value + 1)}
                >
                  Próxima
                </button>
              </nav>
            )}
          </>
        )}
      </section>
    </section>
  )
}
