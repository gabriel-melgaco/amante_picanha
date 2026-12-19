import { useEffect, useRef, useState } from 'react'
import { useAuth } from '../auth/useAuth.js'
import {
  createDispatchBox,
  fetchDispatchBoxes,
  fetchShippingOrigin,
  fetchShippingSettings,
  saveShippingOrigin,
  updateDispatchBox,
  updateShippingSettings,
} from '../api/managementShipping.js'
import AuthAlert from '../components/AuthAlert.jsx'
import FormField from '../components/FormField.jsx'
import { adminErrorMessage, fieldText } from '../components/managementMessages.js'
import {
  parseDecimalInput,
  shippingValueToInput,
} from '../lib/shippingProfile.js'

const ORIGIN_FIELDS = [
  { name: 'sender_name', label: 'Nome do remetente', maxLength: 120, required: true },
  { name: 'postal_code', label: 'CEP', maxLength: 9, required: true, placeholder: '00000-000' },
  { name: 'street', label: 'Logradouro', maxLength: 160, required: true },
  { name: 'number', label: 'Número', maxLength: 30, required: true },
  { name: 'complement', label: 'Complemento', maxLength: 80, required: false },
  { name: 'district', label: 'Bairro', maxLength: 120, required: true },
  { name: 'city', label: 'Cidade', maxLength: 120, required: true },
  { name: 'state', label: 'UF', maxLength: 2, required: true, placeholder: 'SP' },
  { name: 'phone', label: 'Telefone', maxLength: 32, required: true },
  { name: 'email', label: 'E-mail', maxLength: 254, required: true, type: 'email' },
]

const BOX_DECIMALS = {
  inner_length_cm: { places: 2, max: '999999.99', label: 'comprimento interno' },
  inner_width_cm: { places: 2, max: '999999.99', label: 'largura interna' },
  inner_height_cm: { places: 2, max: '999999.99', label: 'altura interna' },
  tare_weight_kg: {
    places: 3,
    max: '99999.999',
    label: 'tara',
    allowZero: true,
  },
  max_gross_weight_kg: {
    places: 3,
    max: '99999.999',
    label: 'peso bruto máximo',
  },
}

function shippingErrorMessage(kind) {
  if (kind === 'network' || kind === 'timeout') {
    return 'Não foi possível conectar ao serviço de frete.'
  }
  if (kind === 'uncertain') return 'Não foi possível concluir a operação.'
  return adminErrorMessage(kind)
}

function originToForm(origin) {
  return Object.fromEntries(
    ORIGIN_FIELDS.map(({ name }) => [name, origin?.[name] ?? '']),
  )
}

function policyToForm(settings) {
  return {
    reservation_minutes: String(settings.reservation_minutes),
    quote_ttl_minutes: String(settings.quote_ttl_minutes),
  }
}

function emptyBoxForm() {
  return {
    id: null,
    name: '',
    inner_length_cm: '',
    inner_width_cm: '',
    inner_height_cm: '',
    tare_weight_kg: '',
    max_gross_weight_kg: '',
    sort_order: '0',
    is_active: true,
    version: 0,
  }
}

function boxToForm(box) {
  return {
    id: box.id,
    name: box.name,
    inner_length_cm: shippingValueToInput(box.inner_length_cm),
    inner_width_cm: shippingValueToInput(box.inner_width_cm),
    inner_height_cm: shippingValueToInput(box.inner_height_cm),
    tare_weight_kg: shippingValueToInput(box.tare_weight_kg),
    max_gross_weight_kg: shippingValueToInput(box.max_gross_weight_kg),
    sort_order: String(box.sort_order),
    is_active: box.is_active,
    version: box.version,
  }
}

function sortBoxes(boxes) {
  return [...boxes].sort(
    (left, right) => (left.sort_order - right.sort_order) || (left.id - right.id),
  )
}

function decimalLess(left, right) {
  if (left.length !== right.length) return left.length < right.length
  return left < right
}

function validateOrigin(form) {
  const errors = {}
  const payload = {}
  for (const { name, required } of ORIGIN_FIELDS) {
    const value = String(form[name] ?? '').trim()
    if (required && !value) {
      errors[name] = 'Este campo é obrigatório.'
    }
    if (name === 'state' && value && !/^[A-Za-z]{2}$/.test(value)) {
      errors.state = 'Informe a UF com 2 letras.'
    }
    if (name === 'postal_code' && value && !/^\d{5}-?\d{3}$/.test(value)) {
      errors.postal_code = 'Informe um CEP com 8 dígitos.'
    }
    if (name === 'email' && value && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(value)) {
      errors.email = 'Informe um e-mail válido.'
    }
    payload[name] = name === 'state' ? value.toUpperCase() : value
  }
  return { errors, payload }
}

function validatePolicy(form) {
  const errors = {}
  const payload = {}
  for (const field of ['reservation_minutes', 'quote_ttl_minutes']) {
    const text = String(form[field] ?? '').trim()
    if (!/^\d+$/.test(text)) {
      errors[field] = 'Informe um inteiro entre 1 e 10080.'
      continue
    }
    const value = Number(text)
    if (value < 1 || value > 10080) {
      errors[field] = 'Informe um inteiro entre 1 e 10080.'
      continue
    }
    payload[field] = value
  }
  return { errors, payload }
}

function validateBox(form) {
  const errors = {}
  const payload = {
    name: String(form.name ?? '').trim(),
    is_active: form.is_active,
  }
  if (!payload.name) errors.name = 'Informe o nome da caixa.'
  if (payload.name.length > 120) {
    errors.name = 'Use no máximo 120 caracteres.'
  }
  for (const [field, meta] of Object.entries(BOX_DECIMALS)) {
    try {
      const parsed = parseDecimalInput(form[field], {
        places: meta.places,
        max: meta.max,
        allowZero: meta.allowZero === true,
      })
      if (parsed === null) {
        errors[field] = `Informe ${meta.label}.`
      } else {
        payload[field] = parsed
      }
    } catch (error) {
      errors[field] = error.message
    }
  }
  if (
    payload.tare_weight_kg
    && payload.max_gross_weight_kg
    && !decimalLess(payload.tare_weight_kg, payload.max_gross_weight_kg)
  ) {
    errors.tare_weight_kg = 'A tara deve ser menor que o peso bruto máximo.'
  }
  const orderText = String(form.sort_order ?? '').trim()
  const order = Number(orderText)
  if (
    !/^\d+$/.test(orderText)
    || !Number.isInteger(order)
    || order < 0
    || order > 2147483647
  ) {
    errors.sort_order = 'Informe um inteiro não negativo.'
  } else {
    payload.sort_order = order
  }
  return { errors, payload }
}

export default function ManagementShipping() {
  const { refresh } = useAuth()
  const [status, setStatus] = useState('loading')
  const [loadError, setLoadError] = useState(null)
  const [refreshing, setRefreshing] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [settings, setSettings] = useState(null)
  const [policyForm, setPolicyForm] = useState({ reservation_minutes: '', quote_ttl_minutes: '' })
  const [policyErrors, setPolicyErrors] = useState({})
  const [origin, setOrigin] = useState(null)
  const [originForm, setOriginForm] = useState(() => originToForm(null))
  const [originErrors, setOriginErrors] = useState({})
  const [boxes, setBoxes] = useState([])
  const [boxForm, setBoxForm] = useState(null)
  const [boxErrors, setBoxErrors] = useState({})
  const [alert, setAlert] = useState(null)
  const [pending, setPending] = useState(null)
  const request = useRef(null)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      request.current?.abort()
    }
  }, [])

  useEffect(() => {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setRefreshing(true)

    Promise.all([
      fetchShippingSettings({ signal: controller.signal }),
      fetchShippingOrigin({ signal: controller.signal }),
      fetchDispatchBoxes({ signal: controller.signal }),
    ]).then(
      ([settingsResult, originResult, boxesResult]) => {
        if (!mounted.current || controller.signal.aborted) return
        setRefreshing(false)
        const results = [settingsResult, originResult, boxesResult]
        const failed = results.find(result => result.kind !== 'ok')
        if (failed) {
          if (failed.kind === 'aborted') return
          setLoadError(failed)
          setStatus(current => (current === 'ready' ? 'ready' : 'error'))
          if (failed.kind === 'anonymous') refresh({ quiet: true })
          return
        }
        setSettings(settingsResult.settings)
        setPolicyForm(policyToForm(settingsResult.settings))
        setOrigin(originResult.origin)
        setOriginForm(originToForm(originResult.origin))
        setBoxes(sortBoxes(boxesResult.boxes))
        setLoadError(null)
        setStatus('ready')
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setRefreshing(false)
        setLoadError({ kind: 'network' })
        setStatus(current => (current === 'ready' ? 'ready' : 'error'))
      },
    )
    return () => controller.abort()
  }, [attempt, refresh])

  function reload() {
    if (pending) return
    setAlert(null)
    setAttempt(value => value + 1)
  }

  function showMutationError(result, {
    conflict,
    uncertain,
    onValidation,
  }) {
    if (result.kind === 'uncertain') {
      setAlert({ tone: 'error', message: uncertain })
      return
    }
    if (result.kind === 'version_conflict' || result.kind === 'conflict') {
      setAlert({ tone: 'error', message: conflict })
      return
    }
    if (result.kind === 'validation') {
      if (onValidation) onValidation(result.fields ?? {})
      if (result.fields?.non_field_errors) {
        setAlert({
          tone: 'error',
          message: fieldText(result.fields.non_field_errors),
        })
      }
      return
    }
    if (result.kind === 'anonymous') refresh({ quiet: true })
    setAlert({ tone: 'error', message: shippingErrorMessage(result.kind) })
  }

  function applyValidationErrors(fields) {
    const next = {}
    for (const [field, messages] of Object.entries(fields)) {
      if (field === 'non_field_errors') continue
      next[field] = fieldText(messages)
    }
    return next
  }

  function updateOriginField(field, value) {
    setOriginForm(current => ({ ...current, [field]: value }))
    setOriginErrors(current => {
      if (!current[field]) return current
      const next = { ...current }
      delete next[field]
      return next
    })
  }

  async function handleOriginSubmit(event) {
    event.preventDefault()
    if (pending) return
    const { errors, payload } = validateOrigin(originForm)
    if (Object.keys(errors).length) {
      setOriginErrors(errors)
      return
    }
    const wasAbsent = origin === null
    setPending('origin')
    setOriginErrors({})
    setAlert(null)
    try {
      const result = await saveShippingOrigin({
        expected_version: origin ? origin.version : 0,
        ...payload,
      })
      if (!mounted.current) return
      if (result.kind === 'ok') {
        setOrigin(result.origin)
        setOriginForm(originToForm(result.origin))
        setAlert({
          tone: 'success',
          message: wasAbsent ? 'Origem cadastrada.' : 'Origem atualizada.',
        })
        return
      }
      showMutationError(result, {
        conflict: 'Os dados de origem mudaram em outra sessão. Recarregue os dados antes de salvar.',
        uncertain: 'Não foi possível confirmar se a origem foi salva. Recarregue os dados antes de tentar de novo.',
        onValidation: fields => setOriginErrors(applyValidationErrors(fields)),
      })
    } catch {
      if (mounted.current) {
        setAlert({
          tone: 'error',
          message: 'Não foi possível confirmar se a origem foi salva. Recarregue os dados antes de tentar de novo.',
        })
      }
    } finally {
      if (mounted.current) setPending(null)
    }
  }

  function updatePolicyField(field, value) {
    setPolicyForm(current => ({ ...current, [field]: value }))
    setPolicyErrors(current => {
      if (!current[field]) return current
      const next = { ...current }
      delete next[field]
      return next
    })
  }

  async function handlePolicySubmit(event) {
    event.preventDefault()
    if (pending || !settings) return
    const { errors, payload } = validatePolicy(policyForm)
    if (Object.keys(errors).length) {
      setPolicyErrors(errors)
      return
    }
    setPending('policy')
    setPolicyErrors({})
    setAlert(null)
    try {
      const result = await updateShippingSettings({
        expected_version: settings.version,
        ...payload,
      })
      if (!mounted.current) return
      if (result.kind === 'ok') {
        setSettings(result.settings)
        setPolicyForm(policyToForm(result.settings))
        setAlert({ tone: 'success', message: 'Política de frete atualizada.' })
        return
      }
      showMutationError(result, {
        conflict: 'A política de frete mudou em outra sessão. Recarregue os dados antes de salvar.',
        uncertain: 'Não foi possível confirmar se a política foi salva. Recarregue os dados antes de tentar de novo.',
        onValidation: fields => setPolicyErrors(applyValidationErrors(fields)),
      })
    } catch {
      if (mounted.current) {
        setAlert({
          tone: 'error',
          message: 'Não foi possível confirmar se a política foi salva. Recarregue os dados antes de tentar de novo.',
        })
      }
    } finally {
      if (mounted.current) setPending(null)
    }
  }

  function startCreateBox() {
    if (pending) return
    setAlert(null)
    setBoxErrors({})
    setBoxForm(emptyBoxForm())
  }

  function startEditBox(box) {
    if (pending) return
    setAlert(null)
    setBoxErrors({})
    setBoxForm(boxToForm(box))
  }

  function closeBoxForm() {
    if (pending) return
    setBoxForm(null)
    setBoxErrors({})
  }

  function updateBoxField(field, value) {
    setBoxForm(current => (current ? { ...current, [field]: value } : current))
    setBoxErrors(current => {
      if (!current[field]) return current
      const next = { ...current }
      delete next[field]
      return next
    })
  }

  async function handleBoxSubmit(event) {
    event.preventDefault()
    if (pending || !boxForm) return
    const { errors, payload } = validateBox(boxForm)
    if (Object.keys(errors).length) {
      setBoxErrors(errors)
      return
    }
    const editing = boxForm.id !== null
    setPending('box')
    setBoxErrors({})
    setAlert(null)
    try {
      const result = editing
        ? await updateDispatchBox(boxForm.id, {
          expected_version: boxForm.version,
          ...payload,
        })
        : await createDispatchBox(payload)
      if (!mounted.current) return
      if (result.kind === 'ok') {
        setBoxes(current => (
          editing
            ? sortBoxes(current.map(item => (
              item.id === result.box.id ? result.box : item
            )))
            : sortBoxes([...current, result.box])
        ))
        setBoxForm(null)
        setAlert({
          tone: 'success',
          message: editing ? 'Caixa atualizada.' : 'Caixa criada.',
        })
        return
      }
      showMutationError(result, {
        conflict: 'A caixa mudou em outra sessão. Recarregue os dados antes de salvar.',
        uncertain: 'Não foi possível confirmar se a caixa foi salva. Recarregue os dados antes de tentar de novo.',
        onValidation: fields => setBoxErrors(applyValidationErrors(fields)),
      })
    } catch {
      if (mounted.current) {
        setAlert({
          tone: 'error',
          message: 'Não foi possível confirmar se a caixa foi salva. Recarregue os dados antes de tentar de novo.',
        })
      }
    } finally {
      if (mounted.current) setPending(null)
    }
  }

  async function toggleBox(box) {
    if (pending) return
    const nextActive = !box.is_active
    setPending(`toggle-${box.id}`)
    setAlert(null)
    try {
      const result = await updateDispatchBox(box.id, {
        expected_version: box.version,
        is_active: nextActive,
      })
      if (!mounted.current) return
      if (result.kind === 'ok') {
        setBoxes(current => sortBoxes(current.map(item => (
          item.id === result.box.id ? result.box : item
        ))))
        setAlert({
          tone: 'success',
          message: nextActive ? 'Caixa ativada.' : 'Caixa desativada.',
        })
        return
      }
      showMutationError(result, {
        conflict: 'A caixa mudou em outra sessão. Recarregue os dados antes de salvar.',
        uncertain: 'Não foi possível confirmar a alteração da caixa. Recarregue os dados antes de tentar de novo.',
      })
    } catch {
      if (mounted.current) {
        setAlert({
          tone: 'error',
          message: 'Não foi possível confirmar a alteração da caixa. Recarregue os dados antes de tentar de novo.',
        })
      }
    } finally {
      if (mounted.current) setPending(null)
    }
  }

  if (status === 'loading') {
    return (
      <section className="account-section" aria-labelledby="shipping-title">
        <h2 id="shipping-title">Frete</h2>
        <p className="account-pending" role="status">
          Carregando configurações de frete…
        </p>
      </section>
    )
  }

  if (status === 'error') {
    return (
      <section className="account-section" aria-labelledby="shipping-title">
        <h2 id="shipping-title">Frete</h2>
        <AuthAlert tone="error" autoFocus>
          {shippingErrorMessage(loadError?.kind)}
        </AuthAlert>
        <div className="account-actions">
          <button className="account-submit" type="button" onClick={reload}>
            Tentar de novo
          </button>
        </div>
      </section>
    )
  }

  return (
    <section
      className="account-section shipping-page"
      aria-labelledby="shipping-title"
      aria-busy={refreshing}
    >
      <div className="account-toolbar">
        <div>
          <h2 id="shipping-title">Frete</h2>
          <p className="field-hint">
            Configure a origem, as caixas de expedição e a política local de
            reserva e cotação.
          </p>
        </div>
        <button
          className="account-secondary"
          type="button"
          onClick={reload}
          disabled={refreshing || Boolean(pending)}
        >
          {refreshing ? 'Atualizando…' : 'Recarregar dados'}
        </button>
      </div>

      {loadError && (
        <AuthAlert tone="error" autoFocus>
          {shippingErrorMessage(loadError.kind)}
        </AuthAlert>
      )}
      {alert && <AuthAlert tone={alert.tone} autoFocus>{alert.message}</AuthAlert>}

      <aside className="shipping-future" aria-label="Próxima fase">
        A conexão com o Melhor Envio, os serviços e as cotações virão em uma
        próxima fase. Nesta tela ficam apenas a origem, as caixas e a política
        locais.
      </aside>

      <section className="shipping-card" aria-labelledby="shipping-origin-title">
        <h3 id="shipping-origin-title">Origem</h3>
        {!origin && (
          <p className="field-hint">Nenhuma origem cadastrada.</p>
        )}
        <form
          className="account-form shipping-form"
          onSubmit={handleOriginSubmit}
          noValidate
        >
          <div className="shipping-grid">
            {ORIGIN_FIELDS.map(field => (
              <FormField
                key={field.name}
                id={`shipping-origin-${field.name}`}
                label={field.label}
                type={field.type ?? 'text'}
                inputMode={field.name === 'postal_code' ? 'numeric' : undefined}
                placeholder={field.placeholder}
                value={originForm[field.name] ?? ''}
                onChange={event => updateOriginField(field.name, event.target.value)}
                error={fieldText(originErrors[field.name])}
                maxLength={field.maxLength}
                disabled={Boolean(pending)}
                autoComplete="off"
              />
            ))}
          </div>
          <div className="account-actions">
            <button
              className="account-submit"
              type="submit"
              disabled={Boolean(pending)}
            >
              {pending === 'origin' ? 'Salvando…' : 'Salvar origem'}
            </button>
          </div>
        </form>
      </section>

      <section className="shipping-card" aria-labelledby="shipping-boxes-title">
        <div className="account-toolbar">
          <h3 id="shipping-boxes-title">Caixas</h3>
          <button
            className="account-secondary"
            type="button"
            onClick={startCreateBox}
            disabled={Boolean(pending)}
          >
            Nova caixa
          </button>
        </div>
        <p className="field-hint">
          Medidas internas e pesos da caixa já montada para envio.
        </p>

        {boxForm && (
          <form
            className="account-form shipping-form"
            onSubmit={handleBoxSubmit}
            noValidate
          >
            <div className="shipping-grid">
              <FormField
                id="shipping-box-name"
                label="Nome da caixa"
                value={boxForm.name}
                onChange={event => updateBoxField('name', event.target.value)}
                error={fieldText(boxErrors.name)}
                maxLength={120}
                disabled={Boolean(pending)}
                autoComplete="off"
              />
              <FormField
                id="shipping-box-inner-length"
                label="Comprimento interno (cm)"
                inputMode="decimal"
                value={boxForm.inner_length_cm}
                onChange={event => updateBoxField('inner_length_cm', event.target.value)}
                error={fieldText(boxErrors.inner_length_cm)}
                maxLength={20}
                disabled={Boolean(pending)}
                autoComplete="off"
              />
              <FormField
                id="shipping-box-inner-width"
                label="Largura interna (cm)"
                inputMode="decimal"
                value={boxForm.inner_width_cm}
                onChange={event => updateBoxField('inner_width_cm', event.target.value)}
                error={fieldText(boxErrors.inner_width_cm)}
                maxLength={20}
                disabled={Boolean(pending)}
                autoComplete="off"
              />
              <FormField
                id="shipping-box-inner-height"
                label="Altura interna (cm)"
                inputMode="decimal"
                value={boxForm.inner_height_cm}
                onChange={event => updateBoxField('inner_height_cm', event.target.value)}
                error={fieldText(boxErrors.inner_height_cm)}
                maxLength={20}
                disabled={Boolean(pending)}
                autoComplete="off"
              />
              <FormField
                id="shipping-box-tare"
                label="Tara (kg)"
                inputMode="decimal"
                value={boxForm.tare_weight_kg}
                onChange={event => updateBoxField('tare_weight_kg', event.target.value)}
                error={fieldText(boxErrors.tare_weight_kg)}
                maxLength={20}
                disabled={Boolean(pending)}
                autoComplete="off"
              />
              <FormField
                id="shipping-box-max-gross"
                label="Peso bruto máximo (kg)"
                inputMode="decimal"
                value={boxForm.max_gross_weight_kg}
                onChange={event => updateBoxField('max_gross_weight_kg', event.target.value)}
                error={fieldText(boxErrors.max_gross_weight_kg)}
                maxLength={20}
                disabled={Boolean(pending)}
                autoComplete="off"
              />
              <FormField
                id="shipping-box-order"
                label="Ordem"
                inputMode="numeric"
                value={boxForm.sort_order}
                onChange={event => updateBoxField('sort_order', event.target.value)}
                error={fieldText(boxErrors.sort_order)}
                maxLength={10}
                disabled={Boolean(pending)}
                autoComplete="off"
              />
            </div>
            <div className="field field--check">
              <label htmlFor="shipping-box-active">
                <input
                  id="shipping-box-active"
                  type="checkbox"
                  checked={boxForm.is_active}
                  onChange={event => updateBoxField('is_active', event.target.checked)}
                  disabled={Boolean(pending)}
                />
                Caixa ativa
              </label>
            </div>
            <div className="account-actions">
              <button
                className="account-submit"
                type="submit"
                disabled={Boolean(pending)}
              >
                {pending === 'box'
                  ? 'Salvando…'
                  : boxForm.id !== null
                    ? 'Salvar caixa'
                    : 'Criar caixa'}
              </button>
              <button
                className="account-secondary"
                type="button"
                onClick={closeBoxForm}
                disabled={Boolean(pending)}
              >
                Cancelar
              </button>
            </div>
          </form>
        )}

        {boxes.length === 0 ? (
          <p className="field-hint">Nenhuma caixa cadastrada.</p>
        ) : (
          <div className="shipping-boxes">
            {boxes.map(box => (
              <article
                className="shipping-box"
                key={box.id}
                aria-labelledby={`shipping-box-${box.id}-name`}
              >
                <div>
                  <h4 id={`shipping-box-${box.id}-name`}>{box.name}</h4>
                  <p>
                    {box.inner_length_cm} × {box.inner_width_cm} ×{' '}
                    {box.inner_height_cm} cm internos · tara {box.tare_weight_kg} kg
                    {' '}· bruto máximo {box.max_gross_weight_kg} kg · ordem{' '}
                    {box.sort_order}
                  </p>
                </div>
                <span
                  className={
                    box.is_active
                      ? 'category-badge category-badge--active'
                      : 'category-badge category-badge--inactive'
                  }
                >
                  {box.is_active ? 'Ativa' : 'Inativa'}
                </span>
                <div className="shipping-box__actions">
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => startEditBox(box)}
                    disabled={Boolean(pending)}
                  >
                    Editar
                  </button>
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => toggleBox(box)}
                    disabled={Boolean(pending)}
                  >
                    {pending === `toggle-${box.id}`
                      ? 'Salvando…'
                      : box.is_active
                        ? 'Desativar'
                        : 'Ativar'}
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="shipping-card" aria-labelledby="shipping-policy-title">
        <h3 id="shipping-policy-title">Política</h3>
        <p className="field-hint">
          Tempo de reserva de estoque e validade das cotações de frete.
        </p>
        {settings && (
          <form
            className="account-form shipping-form"
            onSubmit={handlePolicySubmit}
            noValidate
          >
            <div className="shipping-grid">
              <FormField
                id="shipping-reservation-minutes"
                label="Reserva de estoque (min)"
                inputMode="numeric"
                value={policyForm.reservation_minutes}
                onChange={event => updatePolicyField('reservation_minutes', event.target.value)}
                error={fieldText(policyErrors.reservation_minutes)}
                maxLength={6}
                disabled={Boolean(pending)}
                autoComplete="off"
              />
              <FormField
                id="shipping-quote-ttl-minutes"
                label="Validade da cotação (min)"
                inputMode="numeric"
                value={policyForm.quote_ttl_minutes}
                onChange={event => updatePolicyField('quote_ttl_minutes', event.target.value)}
                error={fieldText(policyErrors.quote_ttl_minutes)}
                maxLength={6}
                disabled={Boolean(pending)}
                autoComplete="off"
              />
              <FormField
                id="shipping-algorithm-version"
                label="Versão do algoritmo"
                value={settings.packing_algorithm_version}
                readOnly
              />
            </div>
            <div className="account-actions">
              <button
                className="account-submit"
                type="submit"
                disabled={Boolean(pending)}
              >
                {pending === 'policy' ? 'Salvando…' : 'Salvar política'}
              </button>
            </div>
          </form>
        )}
      </section>
    </section>
  )
}
