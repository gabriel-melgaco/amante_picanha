import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  createAddress,
  fetchAddress,
  fetchAddresses,
  lookupPostalCode,
  updateAddress,
} from '../api/clients.js'
import useClientPage from '../hooks/useClientPage.js'
import {
  UF_CODES,
  buildAddressPayload,
} from '../lib/clientValidation.js'
import { notifyClientsChanged } from '../lib/clientEvents.js'
import AuthAlert from '../components/AuthAlert.jsx'
import ClientPageLayout from '../components/ClientPageLayout.jsx'
import FormField from '../components/FormField.jsx'
import ReadinessNote from '../components/ReadinessNote.jsx'

const ADDRESS_ERROR_FIELDS = [
  'label',
  'postal_code',
  'street',
  'number',
  'no_number',
  'complement',
  'district',
  'city',
  'state',
]

function emptyAddress() {
  return {
    label: '',
    postal_code: '',
    street: '',
    number: '',
    no_number: false,
    complement: '',
    district: '',
    city: '',
    state: '',
  }
}

function addressValues(address) {
  if (!address) return emptyAddress()
  return {
    label: address.label ?? '',
    postal_code: address.postal_code ?? '',
    street: address.street ?? '',
    number: address.number ?? '',
    no_number: address.no_number === true,
    complement: address.complement ?? '',
    district: address.district ?? '',
    city: address.city ?? '',
    state: address.state ?? '',
  }
}

function pickAddressErrors(fields) {
  const picked = {}
  for (const name of ADDRESS_ERROR_FIELDS) {
    const messages = fields?.[name]
    if (Array.isArray(messages) && typeof messages[0] === 'string') {
      picked[name] = messages[0]
    }
  }
  return picked
}

function generalMessage(result) {
  const messages = result.fields?.non_field_errors
  return Array.isArray(messages) && typeof messages[0] === 'string'
    ? messages[0]
    : 'Revise os campos destacados.'
}

function firstField(errors) {
  return Object.keys(errors)[0] ?? null
}

function formatPostalCode(value) {
  const digits = String(value ?? '').replace(/\D/g, '')
  if (digits.length !== 8) return value
  return `${digits.slice(0, 5)}-${digits.slice(5)}`
}

const ADDRESS_SNAPSHOT_FIELDS = [
  'label',
  'postal_code',
  'street',
  'number',
  'no_number',
  'complement',
  'district',
  'city',
  'state',
]

function matchesSnapshot(address, snapshot) {
  return ADDRESS_SNAPSHOT_FIELDS.every(
    field => (address[field] ?? '') === (snapshot[field] ?? ''),
  )
}

const SUGGESTION_FIELDS = ['street', 'district', 'city', 'state']
const POSTAL_LOOKUP_DEBOUNCE_MS = 400

function canonicalPostalCode(value) {
  if (typeof value !== 'string') return ''
  const digits = value.replace(/-/g, '')
  return /^[0-9]{8}$/.test(digits) ? digits : ''
}

function emptyLookup() {
  return {
    phase: 'idle',
    postalCode: '',
    suggestion: null,
    needsApply: false,
    message: '',
  }
}

function lookupMessage(result) {
  switch (result.kind) {
    case 'not_found':
      return 'CEP não encontrado. Confira o número e preencha o endereço manualmente.'
    case 'rate_limited':
      return 'Muitas consultas de CEP. Aguarde um instante e tente novamente.'
    case 'validation':
      return result.fields?.postal_code?.[0] ?? 'CEP inválido.'
    case 'csrf':
      return 'Sua sessão de segurança expirou. Tente novamente.'
    case 'timeout':
      return 'A consulta de CEP demorou demais. Preencha manualmente ou tente novamente.'
    default:
      return 'Não foi possível consultar o CEP agora. Preencha manualmente ou tente novamente.'
  }
}

export function AddressLines({ address }) {
  return (
    <>
      <p>
        {address.street}, {address.no_number ? 's/n' : address.number}
        {address.complement ? ` — ${address.complement}` : ''}
      </p>
      <p>{address.district} · {address.city} - {address.state}</p>
      <p>CEP {formatPostalCode(address.postal_code)}</p>
    </>
  )
}

function AddressForm({ address, onSaved, onRefresh, onUncertain, onCancel, onReload }) {
  const isEdit = Boolean(address)
  const [values, setValues] = useState(() => addressValues(address))
  const [fieldErrors, setFieldErrors] = useState({})
  const [alert, setAlert] = useState('')
  const [statusMessage, setStatusMessage] = useState('')
  const [pending, setPending] = useState(false)
  const [focusRequest, setFocusRequest] = useState(null)
  const [lookup, setLookup] = useState(emptyLookup)
  const submitting = useRef(false)
  const request = useRef(null)
  const mounted = useRef(true)
  const lookupRequest = useRef(null)
  const lookupTimer = useRef(null)
  const lookupGeneration = useRef(0)
  const lastLookupPostalCode = useRef('')
  const postalCodeChanged = useRef(false)
  const suggestionFields = useRef({})
  const valuesRef = useRef(values)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      request.current?.abort()
      clearTimeout(lookupTimer.current)
      lookupRequest.current?.abort()
      lookupGeneration.current += 1
    }
  }, [])

  useEffect(() => {
    if (focusRequest) document.getElementById(focusRequest.id)?.focus()
  }, [focusRequest])

  function cancelLookup() {
    clearTimeout(lookupTimer.current)
    lookupTimer.current = null
    lookupRequest.current?.abort()
    lookupRequest.current = null
    lookupGeneration.current += 1
  }

  function update(field, value) {
    if (field === 'postal_code') {
      postalCodeChanged.current = true
      const previous = canonicalPostalCode(valuesRef.current.postal_code)
      const next = canonicalPostalCode(value)
      if (next !== previous) {
        cancelLookup()
        lastLookupPostalCode.current = ''
        const auto = suggestionFields.current
        suggestionFields.current = {}
        const current = valuesRef.current
        const updated = { ...current, postal_code: value }
        for (const name of SUGGESTION_FIELDS) {
          if (auto[name] !== undefined && current[name] === auto[name]) {
            updated[name] = ''
          }
        }
        valuesRef.current = updated
        setValues(updated)
        setLookup(emptyLookup())
        setStatusMessage('')
        setFieldErrors(current => {
          if (!current.postal_code) return current
          const nextErrors = { ...current }
          delete nextErrors.postal_code
          return nextErrors
        })
        return
      }
    } else if (SUGGESTION_FIELDS.includes(field)) {
      delete suggestionFields.current[field]
    }

    const updated = { ...valuesRef.current, [field]: value }
    valuesRef.current = updated
    setValues(updated)
    setStatusMessage('')
    if (fieldErrors[field]) {
      setFieldErrors(current => {
        const next = { ...current }
        delete next[field]
        return next
      })
    }
  }

  function applySuggestion(postalCode, suggestion, explicit = false) {
    if (canonicalPostalCode(valuesRef.current.postal_code) !== postalCode) {
      return false
    }

    const current = valuesRef.current
    const auto = suggestionFields.current
    const next = { ...current }
    const changed = []
    const conflicts = []

    for (const field of SUGGESTION_FIELDS) {
      const suggested = suggestion[field] ?? ''
      const currentValue = current[field] ?? ''
      const isAuto = auto[field] !== undefined && currentValue === auto[field]
      const canReplace = explicit || currentValue === '' || isAuto
      if (canReplace) {
        if (next[field] !== suggested) changed.push(field)
        next[field] = suggested
        auto[field] = suggested
      } else if (currentValue !== suggested) {
        conflicts.push(field)
      }
    }

    if (changed.length > 0) {
      valuesRef.current = next
      setValues(next)
      setFieldErrors(currentErrors => {
        const nextErrors = { ...currentErrors }
        for (const field of changed) delete nextErrors[field]
        return nextErrors
      })
    }
    setStatusMessage('')

    const missingStreetOrDistrict = !suggestion.street || !suggestion.district
    const needsApply = !explicit && conflicts.length > 0
    setLookup({
      phase: 'success',
      postalCode,
      suggestion,
      needsApply,
      message: explicit
        ? 'Sugestão aplicada. Confira o endereço e complete o número.'
        : needsApply
          ? 'O CEP foi encontrado. Alguns campos já preenchidos foram preservados; revise a sugestão e aplique se quiser.'
          : missingStreetOrDistrict
            ? 'CEP encontrado, mas sem logradouro ou bairro. Complete os campos manualmente.'
            : 'CEP encontrado. Confira os dados e complete o número.',
    })
    return true
  }

  async function runLookup(postalCode) {
    if (canonicalPostalCode(valuesRef.current.postal_code) !== postalCode) return
    lastLookupPostalCode.current = postalCode
    cancelLookup()
    const generation = ++lookupGeneration.current
    const controller = new AbortController()
    lookupRequest.current = controller
    setLookup({
      ...emptyLookup(),
      phase: 'loading',
      postalCode,
      message: 'Consultando CEP…',
    })

    let result
    try {
      result = await lookupPostalCode(postalCode, { signal: controller.signal })
    } catch {
      result = { kind: 'invalid_response', status: 0 }
    }
    if (!mounted.current || generation !== lookupGeneration.current) return
    if (canonicalPostalCode(valuesRef.current.postal_code) !== postalCode) return
    lookupRequest.current = null
    if (result.kind === 'aborted') return
    if (result.kind === 'ok') {
      applySuggestion(postalCode, result)
      return
    }
    if (['anonymous', 'verification_required', 'inactive', 'forbidden'].includes(result.kind)) {
      setLookup({ ...emptyLookup(), phase: 'auth' })
      await onReload()
      return
    }
    setLookup({
      ...emptyLookup(),
      phase: result.kind,
      postalCode,
      message: lookupMessage(result),
    })
  }

  function applyLookupSuggestion() {
    if (!lookup.suggestion) return
    if (canonicalPostalCode(valuesRef.current.postal_code) !== lookup.postalCode) {
      setLookup(emptyLookup())
      return
    }
    applySuggestion(lookup.postalCode, lookup.suggestion, true)
  }

  function retryLookup() {
    const postalCode = canonicalPostalCode(valuesRef.current.postal_code)
    if (!postalCode) return
    runLookup(postalCode)
  }

  function handleCancel() {
    cancelLookup()
    setLookup(emptyLookup())
    onCancel()
  }

  const runLookupRef = useRef(null)

  useEffect(() => {
    runLookupRef.current = runLookup
  })

  useEffect(() => {
    if (!postalCodeChanged.current) return undefined
    const postalCode = canonicalPostalCode(values.postal_code)
    if (!postalCode) {
      lastLookupPostalCode.current = ''
      return undefined
    }
    if (postalCode === lastLookupPostalCode.current) return undefined
    clearTimeout(lookupTimer.current)
    lookupTimer.current = setTimeout(() => {
      lookupTimer.current = null
      runLookupRef.current?.(postalCode)
    }, POSTAL_LOOKUP_DEBOUNCE_MS)
    return () => {
      clearTimeout(lookupTimer.current)
      lookupTimer.current = null
    }
  }, [values.postal_code])

  function toggleNoNumber(checked) {
    const current = valuesRef.current
    const updated = {
      ...current,
      no_number: checked,
      number: checked ? '' : current.number,
    }
    valuesRef.current = updated
    setValues(updated)
    setStatusMessage('')
    setFieldErrors(current => {
      const next = { ...current }
      delete next.number
      delete next.no_number
      return next
    })
  }

  function focusFirst(errors) {
    const field = firstField(errors)
    if (!field) return
    setFocusRequest({ id: `address-${field}`, nonce: Date.now() })
  }

  async function save(event) {
    event.preventDefault()
    if (pending) return
    setStatusMessage('')
    const { payload, errors } = buildAddressPayload(values)
    if (payload === null) {
      setFieldErrors(errors)
      setAlert('')
      focusFirst(errors)
      return
    }

    cancelLookup()
    setLookup(emptyLookup())

    let body = payload
    if (isEdit) {
      body = {}
      for (const [field, value] of Object.entries(payload)) {
        if ((address[field] ?? '') !== value) body[field] = value
      }
      if (Object.keys(body).length === 0) {
        setStatusMessage('Nenhuma alteração para salvar.')
        return
      }
    }

    if (submitting.current) return
    submitting.current = true
    setPending(true)
    setAlert('')
    setFieldErrors({})
    const controller = new AbortController()
    request.current = controller
    const result = isEdit
      ? await updateAddress(address.id, body, { signal: controller.signal })
      : await createAddress(body, { signal: controller.signal })
    if (!mounted.current) return
    submitting.current = false
    setPending(false)

    if (result.kind === 'ok') {
      onSaved(result.address, isEdit ? 'Endereço atualizado.' : 'Endereço adicionado.')
      return
    }
    if (result.kind === 'validation') {
      const nextErrors = pickAddressErrors(result.fields)
      setFieldErrors(nextErrors)
      setAlert(generalMessage(result))
      focusFirst(nextErrors)
      return
    }
    if (result.kind === 'profile_required') {
      onRefresh('Confirme seu cadastro comercial para salvar endereços.')
      await onReload()
      return
    }
    if (result.kind === 'not_found') {
      onRefresh('Endereço não encontrado. A lista foi atualizada.')
      return
    }
    if (['conflict', 'request_conflict'].includes(result.kind)) {
      onRefresh(isEdit
        ? 'Os dados do endereço mudaram. A lista foi atualizada; edite novamente.'
        : 'Não foi possível concluir o cadastro do endereço. A lista foi atualizada; tente de novo.')
      return
    }
    if (['anonymous', 'verification_required', 'inactive', 'forbidden'].includes(result.kind)) {
      await onReload()
      return
    }
    if (result.kind === 'csrf') {
      setAlert('Sua sessão de segurança expirou. Tente novamente.')
      return
    }
    if (result.kind === 'disabled') {
      setAlert('O serviço de cadastro está indisponível no momento. Tente novamente.')
      return
    }
    if (['network', 'timeout', 'server', 'invalid_response'].includes(result.kind)) {
      onUncertain({
        kind: isEdit ? 'edit' : 'create',
        addressID: isEdit ? address.id : null,
        snapshot: isEdit ? body : payload,
      })
      return
    }
    if (result.kind === 'too_large') {
      setAlert('O envio ficou grande demais. Reduza os dados e tente de novo.')
      return
    }
    setAlert('Não foi possível salvar o endereço. Tente novamente.')
  }

  return (
    <section className="account-section address-form-section" aria-labelledby="address-form-title">
      <h2 id="address-form-title" tabIndex={-1}>
        {isEdit ? 'Editar endereço' : 'Novo endereço'}
      </h2>
      <AuthAlert tone="error">{alert}</AuthAlert>
      {statusMessage && <p className="account-pending" role="status">{statusMessage}</p>}
      <form className="account-form" onSubmit={save} noValidate>
        <FormField
          id="address-label"
          label="Rótulo (opcional)"
          name="label"
          maxLength={50}
          value={values.label}
          onChange={event => update('label', event.target.value)}
          error={fieldErrors.label}
          hint="Por exemplo: Casa, Trabalho."
        />
        <FormField
          id="address-postal_code"
          label="CEP"
          name="postal_code"
          type="text"
          inputMode="numeric"
          autoComplete="postal-code"
          maxLength={9}
          required
          value={values.postal_code}
          onChange={event => update('postal_code', event.target.value)}
          error={fieldErrors.postal_code}
          hint="8 dígitos. Consultamos o CEP para sugerir logradouro, bairro, cidade e UF."
        />
        <div className="postal-lookup" aria-live="polite">
          {lookup.phase === 'loading' && (
            <p className="field-hint" role="status">Consultando CEP…</p>
          )}
          {lookup.phase !== 'idle' && lookup.phase !== 'loading' && lookup.message && (
            <p className="field-hint" role="status">{lookup.message}</p>
          )}
          {lookup.phase === 'success' && lookup.needsApply && (
            <div className="postal-suggestion">
              <p className="field-hint">
                Sugestão para {formatPostalCode(lookup.postalCode)}: {lookup.suggestion.street || 'sem logradouro'}
                {lookup.suggestion.district ? `, ${lookup.suggestion.district}` : ''}
                {' · '}{lookup.suggestion.city} - {lookup.suggestion.state}
              </p>
              <button
                className="account-secondary"
                type="button"
                onClick={applyLookupSuggestion}
                disabled={pending}
              >
                Aplicar sugestão
              </button>
            </div>
          )}
          {lookup.phase !== 'idle' && lookup.phase !== 'loading' && (
            <button
              className="account-secondary"
              type="button"
              onClick={retryLookup}
              disabled={pending}
            >
              {lookup.phase === 'success' ? 'Consultar novamente' : 'Tentar consultar novamente'}
            </button>
          )}
        </div>
        <FormField
          id="address-street"
          label="Logradouro"
          name="street"
          autoComplete="address-line1"
          maxLength={255}
          required
          value={values.street}
          onChange={event => update('street', event.target.value)}
          error={fieldErrors.street}
        />
        <div className="field-row">
          <FormField
            id="address-number"
            label="Número"
            name="number"
            maxLength={20}
            required={!values.no_number}
            disabled={values.no_number}
            value={values.number}
            onChange={event => update('number', event.target.value)}
            error={fieldErrors.number}
          />
          <div className="field field--check">
            <label htmlFor="address-no_number">
              <input
                id="address-no_number"
                name="no_number"
                type="checkbox"
                checked={values.no_number}
                onChange={event => toggleNoNumber(event.target.checked)}
                aria-invalid={fieldErrors.no_number ? 'true' : undefined}
                aria-describedby={fieldErrors.no_number ? 'address-no_number-error' : undefined}
              />
              Sem número
            </label>
            {fieldErrors.no_number && (
              <p id="address-no_number-error" className="field-error">
                {fieldErrors.no_number}
              </p>
            )}
          </div>
        </div>
        <FormField
          id="address-complement"
          label="Complemento (opcional)"
          name="complement"
          autoComplete="address-line2"
          maxLength={255}
          value={values.complement}
          onChange={event => update('complement', event.target.value)}
          error={fieldErrors.complement}
        />
        <FormField
          id="address-district"
          label="Bairro"
          name="district"
          maxLength={120}
          required
          value={values.district}
          onChange={event => update('district', event.target.value)}
          error={fieldErrors.district}
        />
        <FormField
          id="address-city"
          label="Cidade"
          name="city"
          autoComplete="address-level2"
          maxLength={120}
          required
          value={values.city}
          onChange={event => update('city', event.target.value)}
          error={fieldErrors.city}
        />
        <FormField
          id="address-state"
          label="UF"
          name="state"
          as="select"
          required
          value={values.state}
          onChange={event => update('state', event.target.value)}
          error={fieldErrors.state}
        >
          <option value="">Selecione</option>
          {UF_CODES.map(uf => (
            <option key={uf} value={uf}>{uf}</option>
          ))}
        </FormField>
        <div className="account-actions">
          <button className="account-submit" type="submit" disabled={pending}>
            {pending ? 'Salvando…' : 'Salvar endereço'}
          </button>
          <button
            className="account-secondary"
            type="button"
            onClick={handleCancel}
            disabled={pending}
          >
            Cancelar
          </button>
        </div>
      </form>
    </section>
  )
}

export function AddressBook({
  profile,
  onNotice,
  onReload,
  selectable = false,
  selectedId = null,
  onSelect,
  onAddressSaved,
  onWriteUncertain,
  onEditingChange,
  editRequest = null,
  revision = 0,
  notifyChanges = true,
  showReadiness = true,
  title = 'Seus endereços',
}) {
  const [page, setPage] = useState(1)
  const [listRevision, setListRevision] = useState(0)
  const [mode, setMode] = useState(null)
  const [recovery, setRecovery] = useState(null)
  const [endedWarning, setEndedWarning] = useState('')
  const [editFailure, setEditFailure] = useState(null)
  const [editRetry, setEditRetry] = useState(0)
  const returnFocus = useRef(false)
  const recoveryToken = useRef(0)
  const recoveryReading = useRef(false)
  const recoveryRequest = useRef(null)
  const editRequestHandled = useRef(null)
  const editRequestAttempt = useRef(0)
  const editRequestController = useRef(null)
  const [list, setList] = useState({
    phase: 'loading',
    results: [],
    pageSize: 20,
    hasMore: false,
    error: null,
  })
  const epoch = useRef(0)
  const request = useRef(null)
  const listResultsRef = useRef(list.results)
  const noticeRef = useRef(onNotice)

  useEffect(() => {
    const version = ++epoch.current
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setList(current => ({ ...current, phase: 'loading', error: null }))

    fetchAddresses({ page, pageSize: 20, signal: controller.signal }).then(result => {
      if (version !== epoch.current) return
      if (result.kind === 'ok') {
        setList({
          phase: 'ready',
          results: result.results,
          pageSize: result.pageSize,
          hasMore: result.hasMore,
          error: null,
        })
        return
      }
      if (result.kind === 'aborted') return
      setList({
        phase: 'error',
        results: [],
        pageSize: 20,
        hasMore: false,
        error: result,
      })
      if (['anonymous', 'verification_required', 'inactive', 'disabled'].includes(result.kind)) {
        onReload()
      }
    })

    return () => controller.abort()
  }, [page, revision, listRevision, onReload, profile.id])

  useEffect(() => {
    if (mode) {
      document.getElementById('address-form-title')?.focus()
      return
    }
    if (returnFocus.current) {
      returnFocus.current = false
      document.getElementById('address-list-title')?.focus()
    }
  }, [mode])

  useEffect(() => {
    if (recovery?.phase === 'checking') {
      document.getElementById('address-recovery-title')?.focus()
    }
  }, [recovery?.token, recovery?.phase])

  function closeForm() {
    returnFocus.current = true
    setMode(null)
    onEditingChange?.(false)
  }

  function reloadList() {
    setListRevision(current => current + 1)
  }

  function retryEditRequest() {
    if (!editFailure) return
    setEditFailure(null)
    setEditRetry(current => current + 1)
  }

  useEffect(() => () => {
    recoveryToken.current += 1
    recoveryRequest.current?.abort()
    editRequestAttempt.current += 1
    editRequestController.current?.abort()
  }, [])

  useEffect(() => {
    listResultsRef.current = list.results
  }, [list.results])

  useEffect(() => {
    noticeRef.current = onNotice
  }, [onNotice])

  useEffect(() => {
    if (!editRequest?.id) {
      editRequestHandled.current = null
      editRequestAttempt.current += 1
      return undefined
    }
    const nonce = editRequest.nonce ?? editRequest.id
    const requestKey = `${editRequest.id}:${nonce}`
    if (editRequestHandled.current === requestKey) return undefined

    const attempt = ++editRequestAttempt.current
    const local = listResultsRef.current.find(
      address => address.id === editRequest.id,
    )
    if (local) {
      editRequestHandled.current = requestKey
      setEditFailure(null)
      onEditingChange?.(true)
      setMode({ edit: local })
      return undefined
    }

    editRequestController.current?.abort()
    const controller = new AbortController()
    editRequestController.current = controller
    setEditFailure(null)
    fetchAddress(editRequest.id, { signal: controller.signal }).then(result => {
      if (attempt !== editRequestAttempt.current || controller.signal.aborted) return
      if (result.kind === 'ok') {
        editRequestHandled.current = requestKey
        setEditFailure(null)
        onEditingChange?.(true)
        setMode({ edit: result.address })
        return
      }
      if (result.kind === 'aborted') return
      if (result.kind === 'not_found') {
        editRequestHandled.current = requestKey
        setEditFailure(null)
        noticeRef.current('Endereço não encontrado. A lista foi atualizada.')
        reloadList()
        return
      }
      if (['anonymous', 'verification_required', 'inactive'].includes(result.kind)) {
        editRequestHandled.current = requestKey
        setEditFailure(null)
        onReload()
        return
      }
      noticeRef.current('')
      setEditFailure({ id: editRequest.id, nonce })
    })
    return () => controller.abort()
  }, [editRequest?.id, editRequest?.nonce, editRetry])

  function openCreate() {
    onNotice('')
    setEndedWarning('')
    setEditFailure(null)
    onEditingChange?.(true)
    setMode('create')
  }

  function openEdit(address) {
    onNotice('')
    setEndedWarning('')
    setEditFailure(null)
    onEditingChange?.(true)
    setMode({ edit: address })
  }

  function handleSaved(address, message) {
    const editedId = mode?.edit?.id ?? null
    setMode(null)
    setEditFailure(null)
    onEditingChange?.(false)
    onNotice(message)
    onAddressSaved?.(address, editedId)
    if (notifyChanges) notifyClientsChanged('address', address.id)
    reloadList()
  }

  function handleRefresh(message) {
    setMode(null)
    setEditFailure(null)
    onEditingChange?.(false)
    onNotice(message)
    reloadList()
  }

  async function checkCreatePage(operation, pageToCheck) {
    if (recoveryReading.current) return
    recoveryReading.current = true
    const token = operation.token
    recoveryRequest.current?.abort()
    const controller = new AbortController()
    recoveryRequest.current = controller
    setRecovery(current => current?.token === token
      ? { ...current, phase: 'checking', error: null }
      : current)

    const result = await fetchAddresses({
      page: pageToCheck,
      pageSize: 20,
      signal: controller.signal,
    })
    if (token !== recoveryToken.current) return
    recoveryReading.current = false
    if (result.kind === 'aborted') return
    if (result.kind === 'ok') {
      const matches = result.results.filter(address => matchesSnapshot(address, operation.snapshot))
      setRecovery(current => {
        if (!current || current.token !== token) return current
        const candidates = matches.length > 0
          ? [
              ...current.candidates,
              ...matches.filter(
                candidate => !current.candidates.some(existing => existing.id === candidate.id),
              ),
            ]
          : current.candidates
        return {
          ...current,
          phase: candidates.length > 0 ? 'found' : result.hasMore ? 'idle' : 'exhausted',
          nextPage: pageToCheck + 1,
          hasMore: result.hasMore,
          candidates,
          error: null,
        }
      })
      return
    }
    if (['anonymous', 'verification_required', 'inactive'].includes(result.kind)) {
      setRecovery(current => current?.token === token
        ? { ...current, phase: 'error', error: result, nextPage: pageToCheck }
        : current)
      await onReload()
      return
    }
    setRecovery(current => current?.token === token
      ? { ...current, phase: 'error', error: result, nextPage: pageToCheck }
      : current)
  }

  async function checkEdit(operation) {
    if (recoveryReading.current) return
    recoveryReading.current = true
    const token = operation.token
    recoveryRequest.current?.abort()
    const controller = new AbortController()
    recoveryRequest.current = controller
    setRecovery(current => current?.token === token
      ? { ...current, phase: 'checking', error: null }
      : current)

    const result = await fetchAddress(operation.addressID, { signal: controller.signal })
    if (token !== recoveryToken.current) return
    recoveryReading.current = false
    if (result.kind === 'aborted') return
    if (result.kind === 'ok') {
      setRecovery(current => current?.token === token
        ? { ...current, phase: 'found', recovered: result.address, error: null }
        : current)
      return
    }
    if (result.kind === 'not_found') {
      setRecovery(current => current?.token === token
        ? { ...current, phase: 'missing', error: result }
        : current)
      return
    }
    if (['anonymous', 'verification_required', 'inactive'].includes(result.kind)) {
      setRecovery(current => current?.token === token
        ? { ...current, phase: 'error', error: result }
        : current)
      await onReload()
      return
    }
    setRecovery(current => current?.token === token
      ? { ...current, phase: 'error', error: result }
      : current)
  }

  function beginRecovery(operation) {
    onEditingChange?.(true)
    onWriteUncertain?.(operation)
    if (notifyChanges) {
      notifyClientsChanged('address', operation.addressID ?? null, {
        uncertain: true,
      })
    }
    recoveryRequest.current?.abort()
    recoveryReading.current = false
    const token = ++recoveryToken.current
    const next = {
      token,
      kind: operation.kind,
      addressID: operation.addressID,
      snapshot: operation.snapshot,
      phase: 'checking',
      nextPage: 1,
      hasMore: false,
      candidates: [],
      recovered: null,
      error: null,
    }
    setMode(null)
    returnFocus.current = true
    onNotice('')
    setEndedWarning('')
    setRecovery(next)
    if (next.kind === 'edit') checkEdit(next)
    else checkCreatePage(next, 1)
  }

  function restartCreateRecovery() {
    if (!recovery || recovery.kind !== 'create') return
    const restarted = {
      ...recovery,
      candidates: [],
      hasMore: false,
      nextPage: 1,
      recovered: null,
      phase: 'checking',
      error: null,
    }
    setRecovery(restarted)
    checkCreatePage(restarted, 1)
  }

  function retryRecovery() {
    if (!recovery) return
    if (recovery.kind === 'edit') {
      checkEdit(recovery)
      return
    }
    if (recovery.phase === 'exhausted') {
      restartCreateRecovery()
      return
    }
    checkCreatePage(recovery, recovery.nextPage)
  }

  function endRecovery() {
    recoveryRequest.current?.abort()
    recoveryToken.current += 1
    recoveryReading.current = false
    setRecovery(null)
    onEditingChange?.(false)
    setEndedWarning(
      'Verificação encerrada sem confirmação. O envio anterior pode ter gravado ou alterado um endereço; revise a lista antes de editar ou cadastrar novamente.',
    )
    reloadList()
  }

  function editRecovered() {
    if (!recovery?.recovered) return
    recoveryToken.current += 1
    recoveryRequest.current?.abort()
    recoveryReading.current = false
    setRecovery(null)
    reloadList()
    onEditingChange?.(true)
    setMode({ edit: recovery.recovered })
  }

  const editing = mode && mode.edit ? mode.edit : null

  return (
    <section className="account-section" aria-labelledby="address-list-title">
      <div className="account-toolbar">
        <h2 id="address-list-title" tabIndex={-1}>{title}</h2>
        {!mode && !recovery && (
          <button className="account-submit" type="button" onClick={openCreate}>
            Adicionar endereço
          </button>
        )}
      </div>

      {endedWarning && <AuthAlert tone="error" autoFocus>{endedWarning}</AuthAlert>}

      {editFailure
        && editRequest?.id === editFailure.id
        && (editRequest.nonce ?? editRequest.id) === editFailure.nonce && (
        <AuthAlert tone="error">
          Não foi possível abrir o endereço agora. Tente novamente.{' '}
          <button className="account-inline" type="button" onClick={retryEditRequest}>
            Tentar abrir novamente
          </button>
        </AuthAlert>
      )}

      {recovery && (
        <section className="account-section" aria-labelledby="address-recovery-title">
          <h2 id="address-recovery-title" tabIndex={-1}>Verificação pendente</h2>
          {recovery.phase === 'checking' && (
            <p className="account-pending" role="status">
              {recovery.kind === 'edit' ? 'Consultando o endereço…' : 'Consultando os endereços…'}
            </p>
          )}
          {recovery.phase === 'idle' && (
            <p className="account-pending" role="status">
              Ainda não encontramos um endereço com todos os dados enviados. A consulta não terminou: há mais endereços.
            </p>
          )}
          {recovery.phase === 'exhausted' && (
            <AuthAlert tone="error" autoFocus>
              Não encontramos um endereço com todos os dados enviados. A ausência não prova que o envio pendente não será gravado; se a requisição ainda estiver em execução, ela pode concluir depois.
            </AuthAlert>
          )}
          {recovery.phase === 'error' && (
            <AuthAlert tone="error" autoFocus>
              Não foi possível concluir a consulta. O envio anterior continua sem confirmação.
            </AuthAlert>
          )}
          {recovery.phase === 'missing' && (
            <AuthAlert tone="error" autoFocus>
              O endereço não foi encontrado na consulta. O envio anterior não teve resposta conclusiva; revise a lista.
            </AuthAlert>
          )}
          {recovery.kind === 'create' && recovery.candidates.length > 0 && (
            <>
              <AuthAlert tone="error" autoFocus>
                Encontramos um endereço com os mesmos dados enviados. Isso não comprova que este envio criou o registro; pode ser um endereço que já existia. Revise abaixo antes de cadastrar novamente.
              </AuthAlert>
              {recovery.hasMore && (
                <p className="account-pending">
                  Ainda há mais páginas; a consulta não terminou.
                </p>
              )}
              <ul className="address-list">
                {recovery.candidates.map(address => (
                  <li className="address-card" key={address.id} data-address-id={address.id}>
                    <div className="address-card-header">
                      <h3>{address.label || 'Endereço'}</h3>
                    </div>
                    <AddressLines address={address} />
                  </li>
                ))}
              </ul>
            </>
          )}
          {recovery.phase === 'found' && recovery.kind === 'edit' && (
            <>
              <AuthAlert tone="error" autoFocus>
                A consulta mostra o estado persistido do endereço. O envio anterior não teve resposta conclusiva; se ainda estiver em processamento, ele pode alterar o endereço depois.
              </AuthAlert>
              <ul className="address-list">
                <li className="address-card">
                  <div className="address-card-header">
                    <h3>{recovery.recovered.label || 'Endereço'}</h3>
                  </div>
                  <AddressLines address={recovery.recovered} />
                </li>
              </ul>
            </>
          )}
          <div className="account-actions">
            {(recovery.phase === 'idle'
              || (recovery.phase === 'found' && recovery.hasMore)) && (
              <button
                className="account-secondary"
                type="button"
                onClick={() => checkCreatePage(recovery, recovery.nextPage)}
              >
                Verificar próxima página
              </button>
            )}
            {recovery.phase === 'found' && recovery.kind === 'edit' && (
              <>
                <button className="account-secondary" type="button" onClick={editRecovered}>
                  Editar novamente
                </button>
                <button className="account-secondary" type="button" onClick={retryRecovery}>
                  Verificar novamente
                </button>
              </>
            )}
            {recovery.phase === 'found' && recovery.kind === 'create' && (
              <button className="account-secondary" type="button" onClick={restartCreateRecovery}>
                Verificar novamente
              </button>
            )}
            {['exhausted', 'missing', 'error'].includes(recovery.phase) && (
              <button className="account-secondary" type="button" onClick={retryRecovery}>
                {recovery.phase === 'error' ? 'Tentar consulta novamente' : 'Verificar novamente'}
              </button>
            )}
            {recovery.phase !== 'checking' && (
              <button className="account-secondary" type="button" onClick={endRecovery}>
                Encerrar verificação
              </button>
            )}
          </div>
        </section>
      )}

      {mode && (
        <AddressForm
          key={editing ? `edit-${editing.id}` : 'create'}
          address={editing}
          onSaved={handleSaved}
          onRefresh={handleRefresh}
          onUncertain={beginRecovery}
          onCancel={closeForm}
          onReload={onReload}
        />
      )}

      <div aria-live="polite">
        {list.phase === 'loading' && (
          <p className="account-pending" role="status">Carregando endereços…</p>
        )}
        {list.phase === 'error' && (
          <>
            <AuthAlert tone="error" autoFocus>
              {list.error?.kind === 'invalid_response'
                ? 'O serviço respondeu de forma inesperada. Tente novamente.'
                : list.error?.kind === 'timeout'
                  ? 'A conexão demorou demais. Tente novamente.'
                  : 'Não foi possível carregar seus endereços.'}
            </AuthAlert>
            <div className="account-actions">
              <button className="account-secondary" type="button" onClick={reloadList}>
                Tentar de novo
              </button>
            </div>
          </>
        )}
        {list.phase === 'ready' && list.results.length === 0 && (
          <p className="account-pending">Você ainda não tem endereços.</p>
        )}
        {list.phase === 'ready' && list.results.length > 0 && (
          <ul className="address-list">
            {list.results.map(address => {
              const selected = selectable && selectedId === address.id
              return (
                <li
                  className={`address-card${selected ? ' is-selected' : ''}`}
                  key={address.id}
                >
                  <div className="address-card-header">
                    <h3>{address.label || 'Endereço'}</h3>
                    <div className="address-card-actions">
                      {selectable && (
                        <button
                          className={`account-secondary address-select-button${selected ? ' is-selected' : ''}`}
                          type="button"
                          aria-label={`Selecionar endereço ${address.label || address.street}`}
                          aria-pressed={selected}
                          onClick={() => onSelect?.(address)}
                          disabled={Boolean(recovery)}
                        >
                          <svg
                            aria-hidden="true"
                            focusable="false"
                            width="16"
                            height="16"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                          >
                            {selected ? (
                              <path d="m5 12 4 4 10-10" />
                            ) : (
                              <circle cx="12" cy="12" r="8" />
                            )}
                          </svg>
                          {selected ? 'Selecionado' : 'Selecionar'}
                        </button>
                      )}
                      <button
                        className="account-secondary"
                        type="button"
                        aria-label={`Editar endereço ${address.label || address.street}`}
                        onClick={() => openEdit(address)}
                        disabled={Boolean(recovery)}
                      >
                        Editar
                      </button>
                    </div>
                  </div>
                  <AddressLines address={address} />
                </li>
              )
            })}
          </ul>
        )}
        {list.phase === 'ready' && (
          <div className="account-pagination">
            <button
              className="account-secondary"
              type="button"
              onClick={() => setPage(current => Math.max(1, current - 1))}
              disabled={page === 1}
            >
              Anterior
            </button>
            <span>Página {page}</span>
            <button
              className="account-secondary"
              type="button"
              onClick={() => setPage(current => current + 1)}
              disabled={!list.hasMore}
            >
              Próxima
            </button>
          </div>
        )}
      </div>

      {showReadiness && (
        <ReadinessNote revision={`${profile.id}-${listRevision}`} />
      )}
    </section>
  )
}

export default function Addresses({ embedded = false, onOpenCustomer }) {
  const client = useClientPage()
  const [notice, setNotice] = useState('')

  useEffect(() => {
    setNotice('')
  }, [client.user?.id])

  return (
    <ClientPageLayout
      title="Meus endereços"
      intro="Cadastre os endereços que poderão ser usados em uma futura compra. A consulta de CEP sugere logradouro, bairro, cidade e UF; você pode revisar e completar os dados manualmente."
      view={client.view}
      error={client.error}
      onRetry={client.retry}
      embedded={embedded}
    >
      {client.profile === null ? (
        <section className="account-section" aria-labelledby="address-dependency-title">
          <h2 id="address-dependency-title">Confirme seu cadastro comercial primeiro</h2>
          <p className="account-intro">
            Endereços pertencem ao cadastro comercial. Para adicionar ou
            editar endereços, confirme seus dados em Dados para compra.
          </p>
          <div className="account-actions">
            {embedded && onOpenCustomer ? (
              <button className="account-submit" type="button" onClick={onOpenCustomer}>
                Dados para compra
              </button>
            ) : (
              <Link className="account-submit account-submit--link" to="/account/customer">
                Dados para compra
              </Link>
            )}
          </div>
        </section>
      ) : (
        <>
          {notice && <AuthAlert tone="success" autoFocus>{notice}</AuthAlert>}
          <AddressBook
            key={`${client.user?.id}-${client.profile.id}`}
            profile={client.profile}
            onNotice={setNotice}
            onReload={client.reload}
          />
        </>
      )}
    </ClientPageLayout>
  )
}
