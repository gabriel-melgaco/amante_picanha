import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  createAddress,
  fetchAddresses,
  updateAddress,
} from '../api/clients.js'
import useClientPage from '../hooks/useClientPage.js'
import {
  UF_CODES,
  buildAddressPayload,
} from '../lib/clientValidation.js'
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

function AddressForm({ address, onSaved, onRefresh, onCancel, onReload }) {
  const isEdit = Boolean(address)
  const [values, setValues] = useState(() => addressValues(address))
  const [fieldErrors, setFieldErrors] = useState({})
  const [alert, setAlert] = useState('')
  const [statusMessage, setStatusMessage] = useState('')
  const [pending, setPending] = useState(false)
  const [focusRequest, setFocusRequest] = useState(null)
  const submitting = useRef(false)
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
    if (focusRequest) document.getElementById(focusRequest.id)?.focus()
  }, [focusRequest])

  function update(field, value) {
    setValues(current => ({ ...current, [field]: value }))
    setStatusMessage('')
    if (fieldErrors[field]) {
      setFieldErrors(current => {
        const next = { ...current }
        delete next[field]
        return next
      })
    }
  }

  function toggleNoNumber(checked) {
    setValues(current => ({
      ...current,
      no_number: checked,
      number: checked ? '' : current.number,
    }))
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
      onRefresh(
        'Não foi possível confirmar se o endereço foi salvo. A lista foi atualizada; confira antes de tentar novamente.',
      )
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
          hint="8 dígitos. O preenchimento é manual; não consultamos serviços externos."
        />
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
            onClick={onCancel}
            disabled={pending}
          >
            Cancelar
          </button>
        </div>
      </form>
    </section>
  )
}

function AddressBook({ profile, onNotice, onReload }) {
  const [page, setPage] = useState(1)
  const [revision, setRevision] = useState(0)
  const [mode, setMode] = useState(null)
  const returnFocus = useRef(false)
  const [list, setList] = useState({
    phase: 'loading',
    results: [],
    pageSize: 20,
    hasMore: false,
    error: null,
  })
  const epoch = useRef(0)
  const request = useRef(null)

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
  }, [page, revision, onReload, profile.id])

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

  function closeForm() {
    returnFocus.current = true
    setMode(null)
  }

  function reloadList() {
    setRevision(current => current + 1)
  }

  function openCreate() {
    setMode('create')
  }

  function openEdit(address) {
    setMode({ edit: address })
  }

  function handleSaved(address, message) {
    setMode(null)
    onNotice(message)
    reloadList()
  }

  function handleRefresh(message) {
    setMode(null)
    onNotice(message)
    reloadList()
  }

  const editing = mode && mode.edit ? mode.edit : null

  return (
    <section className="account-section" aria-labelledby="address-list-title">
      <div className="account-toolbar">
        <h2 id="address-list-title" tabIndex={-1}>Seus endereços</h2>
        {!mode && (
          <button className="account-submit" type="button" onClick={openCreate}>
            Adicionar endereço
          </button>
        )}
      </div>

      {mode && (
        <AddressForm
          key={editing ? `edit-${editing.id}` : 'create'}
          address={editing}
          onSaved={handleSaved}
          onRefresh={handleRefresh}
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
            {list.results.map(address => (
              <li className="address-card" key={address.id}>
                <div className="address-card-header">
                  <h3>{address.label || 'Endereço'}</h3>
                  <button
                    className="account-secondary"
                    type="button"
                    aria-label={`Editar endereço ${address.label || address.street}`}
                    onClick={() => openEdit(address)}
                  >
                    Editar
                  </button>
                </div>
                <p>
                  {address.street}, {address.no_number ? 's/n' : address.number}
                  {address.complement ? ` — ${address.complement}` : ''}
                </p>
                <p>{address.district} · {address.city} - {address.state}</p>
                <p>CEP {formatPostalCode(address.postal_code)}</p>
              </li>
            ))}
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

      <ReadinessNote revision={`${profile.id}-${revision}`} />
    </section>
  )
}

export default function Addresses() {
  const client = useClientPage()
  const [notice, setNotice] = useState('')

  useEffect(() => {
    setNotice('')
  }, [client.user?.id])

  return (
    <ClientPageLayout
      title="Meus endereços"
      intro="Cadastre os endereços que poderão ser usados em uma futura compra. O preenchimento é manual e não há consulta externa de CEP."
      view={client.view}
      error={client.error}
      onRetry={client.retry}
    >
      {client.profile === null ? (
        <section className="account-section" aria-labelledby="address-dependency-title">
          <h2 id="address-dependency-title">Confirme seu cadastro comercial primeiro</h2>
          <p className="account-intro">
            Endereços pertencem ao cadastro comercial. Para adicionar ou
            editar endereços, confirme seus dados em Dados para compra.
          </p>
          <div className="account-actions">
            <Link className="account-submit account-submit--link" to="/account/customer">
              Dados para compra
            </Link>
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
