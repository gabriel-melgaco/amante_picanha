import { useEffect, useRef, useState } from 'react'
import { useAuth } from '../auth/useAuth.js'
import {
  fetchManagedHomeContent,
  updateManagedHomeContent,
} from '../api/homeContent.js'
import AuthAlert from '../components/AuthAlert.jsx'
import FormField from '../components/FormField.jsx'
import {
  adminErrorMessage,
  fieldText,
  firstFieldError,
} from '../components/managementMessages.js'
import { HOME_CONTENT_FIELDS } from '../lib/homeContent.js'

const LOAD_ERROR_MESSAGE =
  'Não foi possível carregar os textos da página inicial.'
const SAVE_FALLBACK_MESSAGE =
  'Não foi possível salvar os textos da página inicial.'
const CONFLICT_MESSAGE =
  'Os textos mudaram em outra sessão. Recarregue antes de salvar.'
const UNCERTAIN_MESSAGE =
  'Não foi possível confirmar o salvamento. Os dados foram recarregados; confira antes de tentar de novo.'
const UNCERTAIN_KINDS = new Set(['network', 'timeout', 'uncertain'])
const ACCESS_ERROR_KINDS = new Set([
  'anonymous',
  'denied',
  'forbidden',
  'verification_required',
  'inactive',
  'csrf',
])

function contentToForm(content) {
  const form = { version: content.version }
  for (const field of HOME_CONTENT_FIELDS) {
    form[field.key] = content[field.key]
  }
  return form
}

function buildSections() {
  const sections = []
  for (const field of HOME_CONTENT_FIELDS) {
    let section = sections.find(item => item.name === field.section)
    if (!section) {
      section = { name: field.section, fields: [] }
      sections.push(section)
    }
    section.fields.push(field)
  }
  return sections
}

const SECTIONS = buildSections()

export default function ManagementHomeContent() {
  const { refresh } = useAuth()
  const [reloadKey, setReloadKey] = useState(0)
  const [loadedKey, setLoadedKey] = useState(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [form, setForm] = useState(null)
  const [fieldErrors, setFieldErrors] = useState({})
  const [saveError, setSaveError] = useState('')
  const [saveNotice, setSaveNotice] = useState('')
  const [saving, setSaving] = useState(false)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    fetchManagedHomeContent({ signal: controller.signal }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        if (result.kind === 'ok') {
          setForm(contentToForm(result.content))
          setFieldErrors({})
          setLoadFailed(false)
          setLoadedKey(reloadKey)
          return
        }
        if (result.kind === 'anonymous') refresh({ quiet: true })
        setLoadFailed(true)
        setLoadedKey(reloadKey)
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setLoadFailed(true)
        setLoadedKey(reloadKey)
      },
    )
    return () => controller.abort()
  }, [reloadKey, refresh])

  const loading = loadedKey !== reloadKey
  const loadError = !loading && loadFailed

  function updateField(key, value) {
    setForm(current => (current ? { ...current, [key]: value } : current))
  }

  async function saveContent(event) {
    event.preventDefault()
    if (!form || saving) return
    setSaving(true)
    setSaveError('')
    setSaveNotice('')
    setFieldErrors({})
    const payload = { expected_version: form.version }
    for (const field of HOME_CONTENT_FIELDS) {
      payload[field.key] = form[field.key]
    }
    const controller = new AbortController()
    let result
    try {
      result = await updateManagedHomeContent(payload, {
        signal: controller.signal,
      })
    } catch {
      result = { kind: 'uncertain', status: 0 }
    }
    if (!mounted.current) return
    setSaving(false)
    if (result.kind === 'ok') {
      setForm(contentToForm(result.content))
      setSaveNotice('Textos da página inicial salvos.')
      return
    }
    if (result.kind === 'validation') {
      const fields = result.fields ?? {}
      const nextErrors = {}
      for (const [key, messages] of Object.entries(fields)) {
        if (key === 'non_field_errors') continue
        const text = fieldText(messages)
        if (text) nextErrors[key] = text
      }
      setFieldErrors(nextErrors)
      const first = firstFieldError(fields)
      setSaveError(first ? first.text : 'Dados inválidos.')
      return
    }
    if (result.kind === 'version_conflict') {
      setSaveError(CONFLICT_MESSAGE)
      setReloadKey(value => value + 1)
      return
    }
    if (UNCERTAIN_KINDS.has(result.kind)) {
      setSaveError(UNCERTAIN_MESSAGE)
      setReloadKey(value => value + 1)
      return
    }
    if (result.kind === 'anonymous') refresh({ quiet: true })
    if (ACCESS_ERROR_KINDS.has(result.kind)) {
      setSaveError(adminErrorMessage(result.kind))
      return
    }
    setSaveError(SAVE_FALLBACK_MESSAGE)
  }

  return (
    <section
      className="account-section"
      aria-labelledby="home-content-title"
    >
      <div className="account-toolbar">
        <div>
          <h2 id="home-content-title">Página inicial</h2>
          <p className="field-hint">
            Edite os textos exibidos na página inicial da loja.
          </p>
        </div>
      </div>

      {loading && (
        <p className="account-pending" role="status">Carregando textos…</p>
      )}
      {loadError && (
        <>
          <AuthAlert tone="error" autoFocus>
            {LOAD_ERROR_MESSAGE}
          </AuthAlert>
          <div className="account-actions">
            <button
              className="account-submit"
              type="button"
              onClick={() => setReloadKey(value => value + 1)}
            >
              Tentar de novo
            </button>
          </div>
        </>
      )}
      {!loading && !loadError && form && (
        <form
          className="account-form home-content-form"
          onSubmit={saveContent}
          noValidate
          aria-busy={saving}
        >
          {SECTIONS.map(section => (
            <fieldset key={section.name} className="home-content-section">
              <legend>{section.name}</legend>
              {section.fields.map(field => {
                const isTextarea = field.kind === 'textarea'
                const type = field.kind === 'url'
                  ? 'url'
                  : field.kind === 'email'
                    ? 'email'
                    : 'text'
                return (
                  <FormField
                    key={field.key}
                    id={`home-content-${field.key}`}
                    label={field.label}
                    as={isTextarea ? 'textarea' : 'input'}
                    type={isTextarea ? undefined : type}
                    rows={isTextarea ? 3 : undefined}
                    value={form[field.key] ?? ''}
                    maxLength={field.maxLength}
                    hint={field.kind === 'url' ? 'Somente https://' : undefined}
                    error={fieldErrors[field.key]}
                    onChange={event => updateField(
                      field.key,
                      event.target.value,
                    )}
                  />
                )
              })}
            </fieldset>
          ))}
          {saveError && <AuthAlert tone="error" autoFocus>{saveError}</AuthAlert>}
          {saveNotice && <AuthAlert tone="info">{saveNotice}</AuthAlert>}
          <div className="account-actions">
            <button
              className="account-submit"
              type="submit"
              disabled={saving}
            >
              {saving ? 'Salvando…' : 'Salvar textos'}
            </button>
            <span className="order-detail-meta">Versão {form.version}</span>
          </div>
        </form>
      )}
    </section>
  )
}
