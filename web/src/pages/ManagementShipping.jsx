import { useEffect, useRef, useState } from 'react'
import { useAuth } from '../auth/useAuth.js'
import {
  createDispatchBox,
  disconnectMelhorEnvio,
  fetchDispatchBoxes,
  fetchMelhorEnvioConnection,
  fetchMelhorEnvioServices,
  fetchShippingOrigin,
  fetchShippingSettings,
  saveShippingOrigin,
  startMelhorEnvioAuthorization,
  syncMelhorEnvio,
  updateDispatchBox,
  updateMelhorEnvioService,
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
  {
    name: 'document',
    label: 'Documento (CPF/CNPJ)',
    maxLength: 14,
    required: false,
    hint: 'Necessário para emitir envio.',
  },
  {
    name: 'state_register',
    label: 'Inscrição estadual (opcional)',
    maxLength: 30,
    required: false,
  },
  {
    name: 'economic_activity_code',
    label: 'CNAE (opcional)',
    maxLength: 16,
    required: false,
  },
]

const MELHOR_ENVIO_CALLBACK_MESSAGES = {
  connected: { tone: 'success', message: 'Conta do Melhor Envio conectada.' },
  oauth_denied: { tone: 'error', message: 'A autorização no Melhor Envio foi recusada.' },
  oauth_state_invalid: {
    tone: 'error',
    message: 'A solicitação de autorização expirou ou é inválida. Tente novamente.',
  },
  provider_unavailable: {
    tone: 'error',
    message: 'O Melhor Envio está indisponível no momento. Tente novamente.',
  },
  provider_timeout: {
    tone: 'error',
    message: 'O Melhor Envio demorou para responder. Tente novamente.',
  },
  rate_limited: {
    tone: 'error',
    message: 'O Melhor Envio limitou as requisições. Tente novamente em instantes.',
  },
  invalid_response: {
    tone: 'error',
    message: 'O Melhor Envio retornou uma resposta inválida.',
  },
  reauthorization_required: {
    tone: 'error',
    message: 'É necessário reautorizar a conta no Melhor Envio.',
  },
  not_configured: {
    tone: 'error',
    message: 'A integração com o Melhor Envio não está configurada no servidor.',
  },
  already_connected: {
    tone: 'error',
    message: 'Já existe uma conta do Melhor Envio conectada.',
  },
}

const MELHOR_ENVIO_ACTION_MESSAGES = {
  disabled: 'A integração com o Melhor Envio está desativada.',
  not_configured: 'A integração com o Melhor Envio não está configurada no servidor.',
  not_connected: 'Nenhuma conta do Melhor Envio está conectada.',
  already_connected: 'Já existe uma conta do Melhor Envio conectada. Recarregue os dados.',
  oauth_state_invalid: 'A solicitação de autorização expirou ou é inválida. Tente novamente.',
  oauth_denied: 'A autorização no Melhor Envio foi recusada.',
  reauthorization_required: 'É necessário reautorizar a conta no Melhor Envio.',
  provider_timeout: 'O Melhor Envio demorou para responder. Tente novamente.',
  provider_unavailable: 'O Melhor Envio está indisponível no momento. Tente novamente.',
  rate_limited: 'O Melhor Envio limitou as requisições. Tente novamente em instantes.',
  invalid_response: 'O Melhor Envio retornou uma resposta inválida.',
  version_conflict: 'Os dados mudaram em outra sessão. Os dados foram recarregados.',
  service_unavailable: 'Este serviço está indisponível e não pode ser habilitado.',
  not_found: 'Serviço não encontrado. Os dados foram recarregados.',
}

const MELHOR_ENVIO_RELOAD_KINDS = new Set([
  'disabled',
  'not_configured',
  'not_connected',
  'already_connected',
  'reauthorization_required',
  'provider_timeout',
  'provider_unavailable',
  'rate_limited',
  'invalid_response',
  'version_conflict',
  'conflict',
  'not_found',
  'service_unavailable',
  'uncertain',
  'network',
  'timeout',
])

function melhorEnvioActionMessage(kind, uncertainMessage) {
  if (kind === 'uncertain' || kind === 'network' || kind === 'timeout') {
    return uncertainMessage
  }
  if (kind === 'anonymous') return adminErrorMessage('anonymous')
  if (kind === 'denied' || kind === 'forbidden') {
    return adminErrorMessage('denied')
  }
  if (kind === 'csrf') return adminErrorMessage('csrf')
  if (kind === 'inactive') return adminErrorMessage('inactive')
  if (kind === 'verification_required') {
    return adminErrorMessage('verification_required')
  }
  return MELHOR_ENVIO_ACTION_MESSAGES[kind] ?? 'Não foi possível concluir a operação.'
}

function validCallbackCode(code) {
  return Object.hasOwn(MELHOR_ENVIO_CALLBACK_MESSAGES, code)
}

function readMelhorEnvioCallback() {
  if (typeof window === 'undefined' || !window.location) return null
  const url = new URL(window.location.href)
  const raw = url.searchParams.get('melhor_envio')
  if (raw === null) return null
  url.searchParams.delete('melhor_envio')
  const next = `${url.pathname}${url.search}${url.hash}`
  window.history.replaceState(window.history.state, '', next)
  return validCallbackCode(raw) ? raw : 'invalid_callback'
}

function formatDateTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('pt-BR', {
    dateStyle: 'short',
    timeStyle: 'short',
  })
}

function groupServicesByCompany(services) {
  const groups = new Map()
  for (const service of services) {
    const key = service.company.id
    if (!groups.has(key)) {
      groups.set(key, { company: service.company, services: [] })
    }
    groups.get(key).services.push(service)
  }
  return [...groups.values()]
    .map(group => ({
      ...group,
      services: [...group.services].sort(
        (left, right) => (
          left.name.localeCompare(right.name, 'pt-BR')
          || (left.external_id - right.external_id)
          || (left.id - right.id)
        ),
      ),
    }))
    .sort((left, right) => (
      left.company.name.localeCompare(right.company.name, 'pt-BR')
      || (left.company.id - right.company.id)
    ))
}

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
    if (name === 'document' && value && !/^(?:\d{11}|\d{14})$/.test(value)) {
      errors.document = 'Informe CPF (11 dígitos) ou CNPJ (14 dígitos), somente números.'
    }
    if (
      name === 'state_register'
      && value
      && !/^[A-Za-z0-9-]{1,30}$/.test(value)
    ) {
      errors.state_register = 'Use letras, números e hífen (até 30 caracteres).'
    }
    if (
      name === 'economic_activity_code'
      && value
      && !/^\d{1,16}$/.test(value)
    ) {
      errors.economic_activity_code = 'Informe somente números (até 16 dígitos).'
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

export default function ManagementShipping({ navigate } = {}) {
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
  const [connection, setConnection] = useState(null)
  const [services, setServices] = useState([])
  const [confirmingDisconnect, setConfirmingDisconnect] = useState(false)
  const [alert, setAlert] = useState(null)
  const [pending, setPending] = useState(null)
  const request = useRef(null)
  const mounted = useRef(true)
  const callbackHandled = useRef(false)

  useEffect(() => {
    if (callbackHandled.current) return
    callbackHandled.current = true
    const callback = readMelhorEnvioCallback()
    if (callback === null) return
    if (callback === 'invalid_callback') {
      setAlert({
        tone: 'error',
        message: 'Não foi possível concluir a conexão com o Melhor Envio.',
      })
      return
    }
    if (callback === 'connected') refresh({ quiet: true })
    setAlert(MELHOR_ENVIO_CALLBACK_MESSAGES[callback])
  }, [refresh])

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
      fetchMelhorEnvioConnection({ signal: controller.signal }),
      fetchMelhorEnvioServices({ signal: controller.signal }),
    ]).then(
      ([
        settingsResult,
        originResult,
        boxesResult,
        connectionResult,
        servicesResult,
      ]) => {
        if (!mounted.current || controller.signal.aborted) return
        setRefreshing(false)
        const results = [
          settingsResult,
          originResult,
          boxesResult,
          connectionResult,
          servicesResult,
        ]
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
        setConnection(connectionResult.connection)
        setServices(servicesResult.services)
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

  function refreshFromServer() {
    setAttempt(value => value + 1)
  }

  async function refreshServicesFromServer() {
    try {
      const result = await fetchMelhorEnvioServices()
      if (mounted.current && result?.kind === 'ok') {
        setServices(result.services)
      }
    } catch {
      // The next full reload remains the source of truth.
    }
  }

  function handleMelhorEnvioFailure(result, uncertainMessage, { reload = true } = {}) {
    if (result.kind === 'anonymous') refresh({ quiet: true })
    setAlert({
      tone: 'error',
      message: melhorEnvioActionMessage(result.kind, uncertainMessage),
    })
    if (reload && MELHOR_ENVIO_RELOAD_KINDS.has(result.kind)) {
      refreshFromServer()
    }
  }

  async function handleConnect() {
    if (pending) return
    setPending('authorize')
    setAlert(null)
    try {
      const result = await startMelhorEnvioAuthorization()
      if (!mounted.current) return
      if (result.kind === 'ok') {
        const go = navigate ?? (url => window.location.assign(url))
        go(result.authorization_url)
        return
      }
      handleMelhorEnvioFailure(
        result,
        'Não foi possível iniciar a conexão com o Melhor Envio. Os dados foram recarregados.',
      )
    } catch {
      if (mounted.current) {
        setAlert({
          tone: 'error',
          message: 'Não foi possível iniciar a conexão com o Melhor Envio. Os dados foram recarregados.',
        })
        refreshFromServer()
      }
    } finally {
      if (mounted.current) setPending(null)
    }
  }

  async function handleSync() {
    if (pending) return
    setPending('sync')
    setAlert(null)
    try {
      const result = await syncMelhorEnvio()
      if (!mounted.current) return
      if (result.kind === 'ok') {
        setConnection(result.connection)
        setServices(result.services)
        setAlert({ tone: 'success', message: 'Catálogo do Melhor Envio sincronizado.' })
        return
      }
      handleMelhorEnvioFailure(
        result,
        'Não foi possível confirmar a sincronização com o Melhor Envio. Os dados foram recarregados.',
      )
    } catch {
      if (mounted.current) {
        setAlert({
          tone: 'error',
          message: 'Não foi possível confirmar a sincronização com o Melhor Envio. Os dados foram recarregados.',
        })
        refreshFromServer()
      }
    } finally {
      if (mounted.current) setPending(null)
    }
  }

  async function handleDisconnect(version) {
    if (pending) return
    setPending('disconnect')
    setAlert(null)
    try {
      const result = await disconnectMelhorEnvio({
        confirm: true,
        expected_version: version,
      })
      if (!mounted.current) return
      setConfirmingDisconnect(false)
      if (result.kind === 'ok') {
        setConnection(result.connection)
        setAlert({ tone: 'success', message: 'Conta do Melhor Envio desconectada.' })
        await refreshServicesFromServer()
        return
      }
      handleMelhorEnvioFailure(
        result,
        'Não foi possível confirmar a desconexão do Melhor Envio. Os dados foram recarregados.',
      )
      if (result.kind === 'validation') {
        const nonField = fieldText(result.fields?.non_field_errors)
        const confirm = fieldText(result.fields?.confirm)
        setAlert({
          tone: 'error',
          message: confirm || nonField || 'Não foi possível desconectar a conta.',
        })
      }
    } catch {
      if (mounted.current) {
        setAlert({
          tone: 'error',
          message: 'Não foi possível confirmar a desconexão do Melhor Envio. Os dados foram recarregados.',
        })
        refreshFromServer()
      }
    } finally {
      if (mounted.current) setPending(null)
    }
  }

  async function handleToggleService(service) {
    if (pending) return
    const nextEnabled = !service.is_enabled
    setPending(`service-${service.id}`)
    setAlert(null)
    try {
      const result = await updateMelhorEnvioService(service.id, {
        is_enabled: nextEnabled,
        expected_version: service.version,
      })
      if (!mounted.current) return
      if (result.kind === 'ok') {
        setServices(current => current.map(item => (
          item.id === result.service.id ? result.service : item
        )))
        setAlert({
          tone: 'success',
          message: result.service.is_enabled
            ? 'Serviço habilitado localmente.'
            : 'Serviço desabilitado localmente.',
        })
        return
      }
      handleMelhorEnvioFailure(
        result,
        'Não foi possível confirmar a alteração do serviço. Os dados foram recarregados.',
      )
    } catch {
      if (mounted.current) {
        setAlert({
          tone: 'error',
          message: 'Não foi possível confirmar a alteração do serviço. Os dados foram recarregados.',
        })
        refreshFromServer()
      }
    } finally {
      if (mounted.current) setPending(null)
    }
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

  const groupedServices = groupServicesByCompany(services)
  const environmentLabel = connection?.environment === 'production' ? 'Produção' : 'Sandbox'
  const environmentClass = connection?.environment === 'production' ? 'production' : 'sandbox'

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
            Configure a origem, as caixas de expedição, a política local e a
            integração com o Melhor Envio.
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

      <section
        className="shipping-card shipping-melhor-envio"
        aria-labelledby="melhor-envio-title"
        aria-busy={pending === 'authorize' || pending === 'sync' || pending === 'disconnect'}
      >
        <div className="account-toolbar">
          <div>
            <h3 id="melhor-envio-title">Melhor Envio</h3>
            <p className="field-hint">
              Conexão OAuth, conta, validade dos tokens e catálogo de serviços.
            </p>
          </div>
          {connection?.enabled && connection?.configured && (
            <span className={`shipping-env shipping-env--${environmentClass}`}>
              {environmentLabel}
            </span>
          )}
        </div>

        {connection && !connection.enabled && (
          <p className="field-hint" role="status">
            Integração com o Melhor Envio desativada.
          </p>
        )}
        {connection?.enabled && !connection.configured && (
          <p className="field-hint" role="status">
            A integração com o Melhor Envio está ativa, mas a configuração do
            servidor está incompleta.
          </p>
        )}
        {connection?.enabled && connection.configured && connection.status === 'disconnected' && (
          <div className="shipping-melhor-envio__state">
            <p className="field-hint">
              Nenhuma conta conectada. A autorização acontece no ambiente do
              Melhor Envio.
            </p>
            <div className="account-actions">
              <button
                className="account-submit"
                type="button"
                onClick={handleConnect}
                disabled={Boolean(pending)}
              >
                {pending === 'authorize' ? 'Redirecionando…' : 'Conectar'}
              </button>
            </div>
          </div>
        )}
        {connection?.enabled && connection.configured && connection.status !== 'disconnected' && (
          <div className="shipping-melhor-envio__state">
            <dl className="shipping-details">
              <div>
                <dt>Ambiente</dt>
                <dd>
                  <span className={`shipping-env shipping-env--${environmentClass}`}>
                    {environmentLabel}
                  </span>
                </dd>
              </div>
              <div>
                <dt>Conta conectada</dt>
                <dd>
                  {[
                    connection.account?.name,
                    connection.account?.email,
                  ].filter(Boolean).join(' · ') || '—'}
                </dd>
              </div>
              <div>
                <dt>Escopos concedidos</dt>
                <dd>
                  {connection.granted_scopes.length > 0
                    ? connection.granted_scopes.join(', ')
                    : '—'}
                </dd>
              </div>
              <div>
                <dt>Expiração do access token</dt>
                <dd>{formatDateTime(connection.access_token_expires_at)}</dd>
              </div>
              <div>
                <dt>Expiração do refresh token</dt>
                <dd>{formatDateTime(connection.refresh_token_expires_at)}</dd>
              </div>
              <div>
                <dt>Última renovação</dt>
                <dd>{formatDateTime(connection.last_refresh_at)}</dd>
              </div>
              <div>
                <dt>Última sincronização</dt>
                <dd>{formatDateTime(connection.last_sync_at)}</dd>
              </div>
              {connection.last_error_code && (
                <div className="shipping-details__error">
                  <dt>Último erro</dt>
                  <dd>
                    <code>{connection.last_error_code}</code>
                    {connection.last_error_at
                      ? ` · ${formatDateTime(connection.last_error_at)}`
                      : ''}
                  </dd>
                </div>
              )}
            </dl>

            {connection.status === 'reauthorization_required' && (
              <p className="field-hint">
                A autorização atual não é mais válida. Reautorize a conta para
                continuar.
              </p>
            )}
            {connection.status === 'error' && (
              <p className="field-hint">
                A conexão está em estado de erro. Verifique o código acima.
              </p>
            )}

            <div className="account-actions">
              {connection.status === 'reauthorization_required' && (
                <button
                  className="account-submit"
                  type="button"
                  onClick={handleConnect}
                  disabled={Boolean(pending)}
                >
                  {pending === 'authorize' ? 'Redirecionando…' : 'Reautorizar'}
                </button>
              )}
              {connection.status === 'connected' && (
                <button
                  className="account-submit"
                  type="button"
                  onClick={handleSync}
                  disabled={Boolean(pending)}
                >
                  {pending === 'sync' ? 'Sincronizando…' : 'Sincronizar'}
                </button>
              )}
              <button
                className="account-secondary"
                type="button"
                onClick={() => setConfirmingDisconnect(true)}
                disabled={Boolean(pending) || confirmingDisconnect}
              >
                Desconectar
              </button>
            </div>

            {confirmingDisconnect && (
              <div
                className="shipping-disconnect-confirm"
                role="group"
                aria-label="Confirmar desconexão"
              >
                <p>
                  Desconectar apaga os tokens locais. Os serviços ficam
                  indisponíveis para consulta futura e o histórico é preservado.
                </p>
                <div className="account-actions">
                  <button
                    className="account-submit"
                    type="button"
                    onClick={() => handleDisconnect(connection.version)}
                    disabled={Boolean(pending)}
                  >
                    {pending === 'disconnect'
                      ? 'Desconectando…'
                      : 'Confirmar desconexão'}
                  </button>
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => setConfirmingDisconnect(false)}
                    disabled={Boolean(pending)}
                  >
                    Cancelar
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {connection?.enabled && connection.configured && (
        <section
          className="shipping-card shipping-melhor-envio-services"
          aria-labelledby="melhor-envio-services-title"
          aria-busy={pending === 'sync'}
        >
          <h3 id="melhor-envio-services-title">Serviços do Melhor Envio</h3>
          <p className="field-hint">
            Novos serviços começam desabilitados. Serviços ausentes na última
            sincronização ficam indisponíveis sem apagar o histórico.
          </p>
          {services.length === 0 ? (
            <p className="field-hint">Nenhum serviço sincronizado.</p>
          ) : (
            <div className="shipping-companies">
              {groupedServices.map(group => (
                <section
                  className="shipping-company"
                  key={group.company.id}
                  aria-labelledby={`melhor-envio-company-${group.company.id}`}
                >
                  <div className="shipping-company__header">
                    <h4 id={`melhor-envio-company-${group.company.id}`}>
                      {group.company.name}
                    </h4>
                    <span
                      className={
                        group.company.is_available
                          ? 'category-badge category-badge--active'
                          : 'category-badge category-badge--inactive'
                      }
                    >
                      {group.company.is_available ? 'Disponível' : 'Indisponível'}
                    </span>
                  </div>
                  <ul className="shipping-services">
                    {group.services.map(service => {
                      const toggleDisabled = (
                        Boolean(pending)
                        || (!service.is_available && !service.is_enabled)
                      )
                      return (
                        <li className="shipping-service" key={service.id}>
                          <div className="shipping-service__info">
                            <span className="shipping-service__name">
                              {service.name}
                            </span>
                            <span className="shipping-service__meta">
                              ID externo {service.external_id}
                              {service.type ? ` · ${service.type}` : ''}
                              {service.range ? ` · ${service.range}` : ''}
                            </span>
                          </div>
                          <span
                            className={
                              service.is_available
                                ? 'category-badge category-badge--active'
                                : 'category-badge category-badge--inactive'
                            }
                          >
                            {service.is_available ? 'Disponível' : 'Indisponível'}
                          </span>
                          <label className="shipping-service__toggle">
                            <input
                              type="checkbox"
                              checked={service.is_enabled}
                              disabled={toggleDisabled}
                              onChange={() => handleToggleService(service)}
                              aria-label={`Habilitar ${service.name} em ${group.company.name}`}
                            />
                            <span>
                              {pending === `service-${service.id}`
                                ? 'Salvando…'
                                : service.is_enabled
                                  ? 'Habilitado localmente'
                                  : 'Desabilitado localmente'}
                            </span>
                          </label>
                        </li>
                      )
                    })}
                  </ul>
                </section>
              ))}
            </div>
          )}
        </section>
      )}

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
                hint={field.hint}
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
