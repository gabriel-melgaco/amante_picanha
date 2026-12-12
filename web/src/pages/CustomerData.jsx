import { useEffect, useRef, useState } from 'react'
import {
  confirmClientProfile,
  fetchClientProfile,
  updateClientProfile,
} from '../api/clients.js'
import useClientPage from '../hooks/useClientPage.js'
import {
  buildProfileEditPayload,
  buildProfilePayload,
} from '../lib/clientValidation.js'
import { notifyClientsChanged } from '../lib/clientEvents.js'
import AuthAlert from '../components/AuthAlert.jsx'
import ClientPageLayout from '../components/ClientPageLayout.jsx'
import FormField from '../components/FormField.jsx'
import IdentityDialog from '../components/IdentityDialog.jsx'
import ReadinessNote from '../components/ReadinessNote.jsx'

const TYPE_LABELS = {
  PF: 'Pessoa física (PF)',
  PJ: 'Pessoa jurídica (PJ)',
}

const PROFILE_ERROR_FIELDS = [
  'person_type',
  'document',
  'full_name',
  'legal_name',
  'trade_name',
  'responsible_name',
  'phone',
]

const EDIT_FIELDS = {
  PF: ['full_name', 'phone'],
  PJ: ['legal_name', 'trade_name', 'responsible_name', 'phone'],
}

function emptyValues() {
  return {
    document: '',
    full_name: '',
    legal_name: '',
    trade_name: '',
    responsible_name: '',
    phone: '',
  }
}

function editableProfileValues(profile) {
  const names = profile.person_type === 'PF'
    ? { full_name: profile.full_name ?? '' }
    : {
        legal_name: profile.legal_name ?? '',
        trade_name: profile.trade_name ?? '',
        responsible_name: profile.responsible_name ?? '',
      }
  return { ...names, phone: profile.phone }
}

function pickFieldErrors(fields) {
  const picked = {}
  for (const name of PROFILE_ERROR_FIELDS) {
    const messages = fields?.[name]
    if (Array.isArray(messages) && typeof messages[0] === 'string') {
      picked[name] = messages[0]
    }
  }
  return picked
}

function generalMessage(result, fallback = '') {
  const messages = result.fields?.non_field_errors
  if (Array.isArray(messages) && typeof messages[0] === 'string') {
    return messages[0]
  }
  return fallback
}

function firstField(errors) {
  return Object.keys(errors)[0] ?? null
}

function visibleProfileErrors(personType, fields) {
  const allowed = personType === 'PF'
    ? ['person_type', 'document', 'full_name', 'phone']
    : ['person_type', 'document', 'legal_name', 'trade_name', 'responsible_name', 'phone']
  const visible = {}
  const hidden = []
  for (const [field, message] of Object.entries(pickFieldErrors(fields))) {
    if (allowed.includes(field)) visible[field] = message
    else hidden.push(message)
  }
  return { visible, hidden }
}

function AccountNotice({ notice, tone }) {
  return <AuthAlert tone={tone} autoFocus>{notice}</AuthAlert>
}

export function ConfirmProfile({ user, onConfirmed, onNotice, onReload }) {
  const [personType, setPersonType] = useState('PF')
  const [values, setValues] = useState(emptyValues)
  const [fieldErrors, setFieldErrors] = useState({})
  const [alert, setAlert] = useState('')
  const [pending, setPending] = useState(false)
  const [snapshot, setSnapshot] = useState(null)
  const [uncertain, setUncertain] = useState(null)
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

  const suggestion = user?.display_name && user.display_name !== user.email
    ? user.display_name
    : null

  function update(field, value) {
    setValues(current => ({ ...current, [field]: value }))
    if (fieldErrors[field]) {
      setFieldErrors(current => {
        const next = { ...current }
        delete next[field]
        return next
      })
    }
  }

  function focusFirst(errors) {
    const field = firstField(errors)
    if (!field) return
    setFocusRequest({
      id: field === 'person_type'
        ? 'customer-person_type-pf'
        : `customer-${field}`,
      nonce: Date.now(),
    })
  }

  function changeType(nextType) {
    setPersonType(nextType)
    setFieldErrors({})
    setAlert('')
    setValues(current => ({ ...current, document: '' }))
  }

  function review(event) {
    event.preventDefault()
    if (pending || uncertain) return
    const { payload, errors } = buildProfilePayload(personType, values)
    if (payload === null) {
      setFieldErrors(errors)
      setAlert('')
      focusFirst(errors)
      return
    }
    setFieldErrors({})
    setAlert('')
    setSnapshot(payload)
  }

  async function verify(snapshotToCheck) {
    setUncertain({ snapshot: snapshotToCheck, checking: true, checked: false, error: false })
    const controller = new AbortController()
    request.current = controller
    const result = await fetchClientProfile({ signal: controller.signal })
    if (!mounted.current) return

    if (result.kind === 'ok') {
      if (result.profile) {
        setUncertain(null)
        onConfirmed(
          result.profile,
          'O servidor já possui um cadastro para esta conta. Os dados exibidos abaixo são os persistidos.',
        )
      } else {
        setUncertain({ snapshot: snapshotToCheck, checking: false, checked: true, error: false })
      }
      return
    }
    if (result.kind === 'aborted') return
    if (['anonymous', 'verification_required', 'inactive', 'disabled'].includes(result.kind)) {
      await onReload()
      return
    }
    setUncertain({ snapshot: snapshotToCheck, checking: false, checked: false, error: true })
  }

  async function submit(snapshotToSend) {
    if (submitting.current || !snapshotToSend) return
    submitting.current = true
    setPending(true)
    setAlert('')
    const controller = new AbortController()
    request.current = controller
    const result = await confirmClientProfile(snapshotToSend, { signal: controller.signal })
    if (!mounted.current) return
    submitting.current = false
    setPending(false)

    if (result.kind === 'ok') {
      setSnapshot(null)
      onConfirmed(
        result.profile,
        'Cadastro confirmado. Documento e tipo de pessoa agora estão bloqueados.',
      )
      return
    }
    if (result.kind === 'validation') {
      const { visible, hidden } = visibleProfileErrors(personType, result.fields)
      setUncertain(null)
      setSnapshot(null)
      setFieldErrors(visible)
      setAlert(generalMessage(result, hidden[0] ?? 'Revise os campos destacados.'))
      focusFirst(visible)
      return
    }
    if (result.kind === 'document_unavailable') {
      setUncertain(null)
      setSnapshot(null)
      setFieldErrors({ document: 'Este documento já está vinculado a outra conta.' })
      focusFirst({ document: true })
      return
    }
    if (['identity_locked', 'conflict', 'profile_required', 'not_found'].includes(result.kind)) {
      setUncertain(null)
      setSnapshot(null)
      onNotice('O cadastro já foi confirmado ou os dados mudaram. Os dados persistidos estão abaixo.')
      await onReload()
      return
    }
    if (['anonymous', 'verification_required', 'inactive'].includes(result.kind)) {
      setUncertain(null)
      setSnapshot(null)
      await onReload()
      return
    }
    if (result.kind === 'disabled') {
      setUncertain(null)
      setSnapshot(null)
      setAlert('O serviço de cadastro está indisponível no momento. Tente novamente.')
      return
    }
    if (result.kind === 'forbidden') {
      setUncertain(null)
      setSnapshot(null)
      setAlert('Acesso não autorizado a esta operação.')
      return
    }
    if (result.kind === 'csrf') {
      setUncertain(null)
      setSnapshot(null)
      setAlert('Sua sessão de segurança expirou. Revise os dados e use “Revisar cadastro” de novo.')
      return
    }
    if (['network', 'timeout', 'server', 'invalid_response'].includes(result.kind)) {
      setSnapshot(null)
      await verify(snapshotToSend)
      return
    }
    if (result.kind === 'too_large') {
      setUncertain(null)
      setSnapshot(null)
      setAlert('O envio ficou grande demais. Reduza os dados e tente de novo.')
      return
    }
    setUncertain(null)
    setSnapshot(null)
    setAlert('Não foi possível confirmar o cadastro. Tente novamente.')
  }

  if (uncertain) {
    return (
      <section className="account-section" aria-labelledby="uncertain-title">
        <h2 id="uncertain-title">Confirmação pendente</h2>
        <AuthAlert tone="error" autoFocus>
          {uncertain.checking
            ? 'Verificando o estado do cadastro…'
            : uncertain.error
              ? 'Não foi possível verificar o estado do cadastro. Nenhuma nova confirmação será enviada até essa consulta funcionar.'
              : 'Não encontramos um cadastro confirmado agora. Você pode repetir a confirmação com os mesmos dados revisados.'}
        </AuthAlert>
        <p className="account-pending">
          O envio anterior não teve resposta conclusiva. O servidor é a
          autoridade sobre o estado persistido.
        </p>
        <div className="account-actions">
          <button
            className="account-submit"
            type="button"
            onClick={() => verify(uncertain.snapshot)}
            disabled={uncertain.checking || pending}
          >
            {uncertain.checking ? 'Verificando…' : 'Verificar estado'}
          </button>
          {uncertain.checked && !uncertain.error && (
            <>
              <button
                className="account-secondary"
                type="button"
                onClick={() => submit(uncertain.snapshot)}
                disabled={uncertain.checking || pending}
              >
                Tentar confirmar novamente
              </button>
              <button
                className="account-secondary"
                type="button"
                onClick={() => setUncertain(null)}
                disabled={uncertain.checking || pending}
              >
                Voltar ao formulário
              </button>
            </>
          )}
        </div>
      </section>
    )
  }

  const isPF = personType === 'PF'
  return (
    <section className="account-section" aria-labelledby="confirm-profile-title">
      <h2 id="confirm-profile-title">Confirme seu cadastro comercial</h2>
      <p className="account-intro">
        Esses dados serão necessários para prosseguir ao futuro checkout. Eles
        não são exigidos para navegar, usar o carrinho ou entrar com Google.
      </p>
      <AuthAlert tone="error">{alert}</AuthAlert>
      <form className="account-form" onSubmit={review} noValidate>
        <fieldset
          className="account-fieldset"
          aria-describedby={fieldErrors.person_type ? 'customer-person_type-error' : undefined}
        >
          <legend>Tipo de pessoa</legend>
          <label className="account-choice">
            <input
              id="customer-person_type-pf"
              type="radio"
              name="person-type"
              value="PF"
              checked={isPF}
              onChange={() => changeType('PF')}
              disabled={pending}
            />
            Pessoa física (PF)
          </label>
          <label className="account-choice">
            <input
              id="customer-person_type-pj"
              type="radio"
              name="person-type"
              value="PJ"
              checked={!isPF}
              onChange={() => changeType('PJ')}
              disabled={pending}
            />
            Pessoa jurídica (PJ)
          </label>
          {fieldErrors.person_type && (
            <p id="customer-person_type-error" className="field-error">
              {fieldErrors.person_type}
            </p>
          )}
        </fieldset>

        {isPF ? (
          <>
            <FormField
              id="customer-full_name"
              label="Nome completo"
              name="full_name"
              autoComplete="name"
              required
              value={values.full_name}
              onChange={event => update('full_name', event.target.value)}
              error={fieldErrors.full_name}
              hint={suggestion && (
                <>
                  Nome da conta: {suggestion}.{' '}
                  <button
                    className="account-inline"
                    type="button"
                    onClick={() => update('full_name', suggestion)}
                  >
                    Usar este nome
                  </button>
                </>
              )}
            />
            <FormField
              id="customer-document"
              label="CPF"
              name="document"
              type="text"
              inputMode="text"
              autoComplete="off"
              maxLength={18}
              required
              value={values.document}
              onChange={event => update('document', event.target.value)}
              error={fieldErrors.document}
              hint="Digite números; pontos e traço são aceitos."
            />
          </>
        ) : (
          <>
            <FormField
              id="customer-legal_name"
              label="Razão social"
              name="legal_name"
              autoComplete="organization"
              required
              value={values.legal_name}
              onChange={event => update('legal_name', event.target.value)}
              error={fieldErrors.legal_name}
            />
            <FormField
              id="customer-trade_name"
              label="Nome fantasia (opcional)"
              name="trade_name"
              value={values.trade_name}
              onChange={event => update('trade_name', event.target.value)}
              error={fieldErrors.trade_name}
            />
            <FormField
              id="customer-responsible_name"
              label="Nome do responsável"
              name="responsible_name"
              autoComplete="name"
              required
              value={values.responsible_name}
              onChange={event => update('responsible_name', event.target.value)}
              error={fieldErrors.responsible_name}
              hint={suggestion && (
                <>
                  Nome da conta: {suggestion}.{' '}
                  <button
                    className="account-inline"
                    type="button"
                    onClick={() => update('responsible_name', suggestion)}
                  >
                    Usar como responsável
                  </button>
                </>
              )}
            />
            <FormField
              id="customer-document"
              label="CNPJ"
              name="document"
              type="text"
              inputMode="text"
              autoComplete="off"
              maxLength={18}
              required
              value={values.document}
              onChange={event => update('document', event.target.value)}
              error={fieldErrors.document}
              hint="Aceita letras e números; pontos, barra e traço são aceitos. Zeros à esquerda são preservados."
            />
          </>
        )}

        <FormField
          id="customer-phone"
          label="Telefone com DDD"
          name="phone"
          type="tel"
          inputMode="tel"
          autoComplete="tel"
          required
          value={values.phone}
          onChange={event => update('phone', event.target.value)}
          error={fieldErrors.phone}
          hint="DDD e número, com 10 ou 11 dígitos."
        />

        <div className="account-actions">
          <button className="account-submit" type="submit" disabled={pending}>
            Revisar cadastro
          </button>
        </div>
      </form>

      <IdentityDialog
        open={snapshot !== null}
        snapshot={snapshot}
        pending={pending}
        onClose={() => {
          if (pending) return
          setSnapshot(null)
        }}
        onConfirm={() => submit(snapshot)}
      />
    </section>
  )
}

export function EditProfile({
  profile,
  onSaved,
  onReload,
  onWriteUncertain,
  notifyChanges = true,
}) {
  const [values, setValues] = useState(() => editableProfileValues(profile))
  const [fieldErrors, setFieldErrors] = useState({})
  const [alert, setAlert] = useState('')
  const [statusMessage, setStatusMessage] = useState('')
  const [pending, setPending] = useState(false)
  const [uncertain, setUncertain] = useState(null)
  const [checking, setChecking] = useState(false)
  const [focusRequest, setFocusRequest] = useState(null)
  const submitting = useRef(false)
  const reading = useRef(false)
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

  function focusFirst(errors) {
    const field = firstField(errors)
    if (!field) return
    setFocusRequest({
      id: `customer-edit-${field}`,
      nonce: Date.now(),
    })
  }

  async function readPersisted(snapshot) {
    if (!snapshot || reading.current) return
    reading.current = true
    setChecking(true)
    setAlert('O envio anterior não teve resposta conclusiva. Consultando o estado do cadastro…')
    const controller = new AbortController()
    request.current = controller
    const result = await fetchClientProfile({ signal: controller.signal })
    if (!mounted.current) return
    reading.current = false
    setChecking(false)
    if (result.kind === 'ok') {
      if (result.profile) {
        const persisted = Object.entries(snapshot).every(
          ([field, value]) => (result.profile[field] ?? '') === value,
        )
        setValues(editableProfileValues(result.profile))
        setFieldErrors({})
        setUncertain(null)
        setAlert('')
        if (persisted) {
          onSaved(
            result.profile,
            'Não foi possível confirmar a resposta, mas o cadastro foi consultado: a alteração está persistida. Os dados abaixo são os do servidor.',
          )
        } else {
          onSaved(
            result.profile,
            'A consulta foi concluída, mas a alteração enviada não aparece no cadastro persistido. O envio anterior não teve resposta conclusiva; se ainda estiver em processamento, ele pode ser aplicado depois. Confira os dados e salve de novo se necessário.',
            'error',
          )
        }
      } else {
        setAlert('O cadastro não foi encontrado na consulta. O envio anterior continua sem confirmação; consulte novamente antes de salvar.')
      }
      return
    }
    if (result.kind === 'aborted') return
    if (['anonymous', 'verification_required', 'inactive', 'disabled'].includes(result.kind)) {
      await onReload()
      return
    }
    setAlert('Não foi possível verificar o estado do cadastro. O envio anterior continua sem confirmação; consulte novamente antes de salvar.')
  }

  async function save(event) {
    event.preventDefault()
    if (pending || uncertain) return
    setStatusMessage('')
    const { payload, errors } = buildProfileEditPayload(
      profile.person_type,
      profile,
      values,
    )
    if (payload === null) {
      setFieldErrors(errors)
      setAlert('')
      focusFirst(errors)
      return
    }
    if (Object.keys(payload).length === 0) {
      setStatusMessage('Nenhuma alteração para salvar.')
      return
    }
    if (submitting.current) return
    submitting.current = true
    setPending(true)
    setAlert('')
    setFieldErrors({})
    const controller = new AbortController()
    request.current = controller
    const result = await updateClientProfile(payload, { signal: controller.signal })
    if (!mounted.current) return
    submitting.current = false
    setPending(false)

    if (result.kind === 'ok') {
      onSaved(result.profile, 'Dados atualizados.')
      return
    }
    if (result.kind === 'validation') {
      const nextErrors = pickFieldErrors(result.fields)
      setFieldErrors(nextErrors)
      setAlert(generalMessage(result, 'Revise os campos destacados.'))
      focusFirst(nextErrors)
      return
    }
    if (result.kind === 'identity_locked') {
      const reload = await onReload({ quiet: true })
      if (reload.kind === 'ok' && reload.profile) {
        onSaved(
          reload.profile,
          'A identidade deste cadastro foi alterada. Os dados foram recarregados; revise antes de editar.',
        )
      } else if (reload.kind !== 'stale') {
        await onReload()
      }
      return
    }
    if (['conflict', 'profile_required', 'not_found'].includes(result.kind)) {
      const reload = await onReload({ quiet: true })
      if (reload.kind === 'ok' && reload.profile) {
        onSaved(
          reload.profile,
          'Os dados mudaram enquanto você editava. A versão atual foi carregada; revise antes de salvar de novo.',
        )
      } else if (reload.kind !== 'stale') {
        await onReload()
      }
      return
    }
    if (['anonymous', 'verification_required', 'inactive'].includes(result.kind)) {
      await onReload()
      return
    }
    if (result.kind === 'disabled') {
      setAlert('O serviço de cadastro está indisponível no momento. Tente novamente.')
      return
    }
    if (result.kind === 'forbidden') {
      setAlert('Acesso não autorizado a esta operação.')
      return
    }
    if (result.kind === 'csrf') {
      setAlert('Sua sessão de segurança expirou. Tente novamente.')
      return
    }
    if (['network', 'timeout', 'server', 'invalid_response'].includes(result.kind)) {
      onWriteUncertain?.()
      if (notifyChanges) {
        notifyClientsChanged('profile', null, { uncertain: true })
      }
      setUncertain(payload)
      await readPersisted(payload)
      return
    }
    setAlert('Não foi possível salvar os dados. Tente novamente.')
  }

  return (
    <section className="account-section" aria-labelledby="edit-profile-title">
      <h2 id="edit-profile-title">Dados confirmados</h2>
      <div className="customer-identity">
        <p>
          <span className="identity-label">Tipo de pessoa</span>
          <strong>{TYPE_LABELS[profile.person_type]}</strong>
        </p>
        <p>
          <span className="identity-label">Documento</span>
          <strong>{profile.document_masked}</strong>
        </p>
        <p className="field-hint">
          Tipo de pessoa e documento não podem ser alterados pelo cliente.
          Correções devem ser solicitadas à administração.
        </p>
      </div>

      <AuthAlert tone="error">{alert}</AuthAlert>
      {statusMessage && <p className="account-pending" role="status">{statusMessage}</p>}
      <form className="account-form" onSubmit={save} noValidate>
        {(EDIT_FIELDS[profile.person_type] ?? []).map(field => {
          if (field === 'phone') {
            return (
              <FormField
                key={field}
                id="customer-edit-phone"
                label="Telefone com DDD"
                name="phone"
                type="tel"
                inputMode="tel"
                autoComplete="tel"
                required
                value={values.phone}
                onChange={event => update('phone', event.target.value)}
                error={fieldErrors.phone}
                hint="DDD e número, com 10 ou 11 dígitos."
                disabled={pending || uncertain !== null}
              />
            )
          }
          const labels = {
            full_name: 'Nome completo',
            legal_name: 'Razão social',
            trade_name: 'Nome fantasia (opcional)',
            responsible_name: 'Nome do responsável',
          }
          return (
            <FormField
              key={field}
              id={`customer-edit-${field}`}
              label={labels[field]}
              name={field}
              autoComplete={field === 'trade_name' ? 'organization' : 'name'}
              value={values[field]}
              onChange={event => update(field, event.target.value)}
              error={fieldErrors[field]}
              disabled={pending || uncertain !== null}
            />
          )
        })}
        <div className="account-actions">
          <button
            className="account-submit"
            type="submit"
            disabled={pending || uncertain !== null}
          >
            {pending ? 'Salvando…' : 'Salvar alterações'}
          </button>
          {uncertain && (
            <button
              className="account-secondary"
              type="button"
              onClick={() => readPersisted(uncertain)}
              disabled={pending || checking}
            >
              {checking ? 'Consultando…' : 'Verificar estado'}
            </button>
          )}
        </div>
      </form>
    </section>
  )
}

export default function CustomerData({ embedded = false }) {
  const client = useClientPage()
  const [notice, setNotice] = useState(null)

  useEffect(() => {
    setNotice(null)
  }, [client.user?.id])

  function handleSaved(profile, message, tone = 'success') {
    client.setProfile(profile)
    setNotice(message ? { message, tone } : null)
    notifyClientsChanged('profile', null, { uncertain: tone === 'error' })
  }

  function handleNotice(message) {
    setNotice({ message, tone: 'success' })
  }

  return (
    <ClientPageLayout
      title="Dados para compra"
      intro="Informe os dados necessários para uma futura compra. Você pode continuar navegando pelo catálogo sem preencher nada agora."
      view={client.view}
      error={client.error}
      onRetry={client.retry}
      embedded={embedded}
    >
      {client.profile && (
        <>
          <ReadinessNote revision={client.profile.updated_at} />
          {notice && <AccountNotice notice={notice.message} tone={notice.tone} />}
          <EditProfile
            key={`${client.user?.id}-${client.profile.id}-${client.profile.updated_at}`}
            profile={client.profile}
            onSaved={handleSaved}
            onReload={client.reload}
          />
        </>
      )}
      {client.profile === null && (
        <>
          <ConfirmProfile
            key={client.user?.id}
            user={client.user}
            onConfirmed={handleSaved}
            onNotice={handleNotice}
            onReload={client.reload}
          />
          {notice && <AccountNotice notice={notice.message} tone={notice.tone} />}
        </>
      )}
    </ClientPageLayout>
  )
}
