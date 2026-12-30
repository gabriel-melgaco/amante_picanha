import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { createPortal } from 'react-dom'
import {
  HOME_CONTENT_FIELD_MAP,
} from '../lib/homeContent.js'
import { HomeContentEditorContext } from '../lib/HomeContentEditorContext.jsx'
import FormField from './FormField.jsx'
import {
  adminErrorMessage,
  fieldText,
} from './managementMessages.js'

const HINT_MESSAGE = 'Duplo clique em um texto para editar.'
const LOADING_MESSAGE = 'Carregando textos para edição…'
const LOAD_ERROR_MESSAGE = 'Não foi possível carregar os textos para edição.'
const SUCCESS_MESSAGE = 'Texto atualizado.'
const CONFLICT_MESSAGE =
  'Os textos mudaram em outra sessão. Recarregue antes de salvar.'
const UNCERTAIN_MESSAGE =
  'Não foi possível confirmar o salvamento. Os dados foram recarregados; confira antes de tentar de novo.'
const SAVE_FALLBACK_MESSAGE =
  'Não foi possível salvar os textos da página inicial.'

const UNCERTAIN_KINDS = new Set(['network', 'timeout', 'uncertain'])
const ACCESS_ERROR_KINDS = new Set([
  'anonymous',
  'denied',
  'forbidden',
  'verification_required',
  'inactive',
  'csrf',
])

function EditBar({ canEditReady, status, notice, onRetry }) {
  const loadFailed = !canEditReady && status === 'error'
  let tone = 'info'
  let text = HINT_MESSAGE

  if (notice) {
    tone = notice.tone
    text = notice.text
  } else if (!canEditReady) {
    if (status === 'loading' || status === 'idle') {
      text = LOADING_MESSAGE
    } else {
      tone = 'error'
      text = LOAD_ERROR_MESSAGE
    }
  }

  return (
    <div
      className={`home-edit-bar home-edit-bar--${tone}`}
      role={tone === 'error' ? 'alert' : 'status'}
      aria-live={tone === 'error' ? 'assertive' : 'polite'}
    >
      <span>{text}</span>
      {loadFailed && (
        <button
          type="button"
          className="home-edit-bar-retry"
          onClick={onRetry}
        >
          Tentar de novo
        </button>
      )}
    </div>
  )
}

function HomeEditorPanel({
  session,
  content,
  saving,
  fieldErrors,
  onSave,
  onClose,
}) {
  const fields = session.fields
  const fieldDefs = fields
    .map(key => HOME_CONTENT_FIELD_MAP[key])
    .filter(Boolean)
  const [values, setValues] = useState(() => Object.fromEntries(
    fields.map(key => [key, content[key] ?? '']),
  ))
  const [position, setPosition] = useState({
    left: 8,
    top: 8,
    width: 352,
  })
  const panelRef = useRef(null)
  const anchor = session.anchor

  useLayoutEffect(() => {
    function place() {
      if (!anchor) return
      const rect = anchor.getBoundingClientRect()
      const width = Math.min(352, Math.max(0, window.innerWidth - 16))
      const height = Math.min(
        panelRef.current?.getBoundingClientRect().height || 240,
        Math.max(0, window.innerHeight - 16),
      )
      const maxLeft = Math.max(8, window.innerWidth - width - 8)
      const left = Math.min(Math.max(8, rect.left), maxLeft)
      let top = rect.bottom + 8
      if (top + height > window.innerHeight - 8) {
        top = Math.max(8, rect.top - height - 8)
      }
      top = Math.min(top, Math.max(8, window.innerHeight - height - 8))
      setPosition(current => (
        current.left === left
        && current.top === top
        && current.width === width
          ? current
          : { left, top, width }
      ))
    }
    place()
    window.addEventListener('scroll', place, true)
    window.addEventListener('resize', place)
    let observer
    if (panelRef.current && typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(place)
      observer.observe(panelRef.current)
    }
    return () => {
      window.removeEventListener('scroll', place, true)
      window.removeEventListener('resize', place)
      observer?.disconnect()
    }
  }, [anchor, session.id, fieldErrors])

  useEffect(() => {
    panelRef.current?.querySelector('input, textarea')?.focus()
  }, [])

  useEffect(() => {
    function handleKeyDown(event) {
      if (event.key !== 'Escape' || saving) return
      event.preventDefault()
      onClose()
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [onClose, saving])

  const first = fieldDefs[0]
  const title = fieldDefs.length > 1
    ? 'Editar texto e link'
    : first?.kind === 'url'
      ? 'Editar link'
      : first?.kind === 'email'
        ? 'Editar e-mail'
        : 'Editar texto'
  const genericError = fieldText(fieldErrors.non_field_errors)

  function updateValue(key, value) {
    setValues(current => ({ ...current, [key]: value }))
  }

  function handleSubmit(event) {
    event.preventDefault()
    if (saving) return
    onSave(values)
  }

  return (
    <form
      ref={panelRef}
      className="home-content-editor"
      style={{
        left: `${position.left}px`,
        top: `${position.top}px`,
        width: `${position.width}px`,
      }}
      onSubmit={handleSubmit}
      noValidate
      aria-label={title}
    >
      <h2>{title}</h2>
      {genericError && (
        <p className="field-error" role="alert">{genericError}</p>
      )}
      {fieldDefs.map(field => {
        const isTextarea = field.kind === 'textarea'
        const type = field.kind === 'url'
          ? 'url'
          : field.kind === 'email'
            ? 'email'
            : 'text'
        return (
          <FormField
            key={field.key}
            id={`home-editor-${field.key}`}
            label={field.label}
            as={isTextarea ? 'textarea' : 'input'}
            type={isTextarea ? undefined : type}
            rows={isTextarea ? 3 : undefined}
            value={values[field.key] ?? ''}
            maxLength={field.maxLength}
            hint={field.kind === 'url' ? 'Somente https://' : undefined}
            error={fieldText(fieldErrors[field.key])}
            onChange={event => updateValue(field.key, event.target.value)}
          />
        )
      })}
      <div className="account-actions">
        <button
          className="account-submit"
          type="submit"
          disabled={saving}
        >
          {saving ? 'Salvando…' : 'Salvar'}
        </button>
        <button
          className="account-secondary"
          type="button"
          onClick={onClose}
          disabled={saving}
        >
          Cancelar
        </button>
      </div>
    </form>
  )
}

export function HomeContentEditorProvider({
  canEdit = false,
  version,
  status,
  saving = false,
  identity = null,
  content,
  saveFields,
  reload,
  onSessionExpired,
  children,
}) {
  const canEditReady = Boolean(canEdit && version !== null)
  const [session, setSession] = useState(null)
  const [notice, setNotice] = useState(null)
  const [fieldErrors, setFieldErrors] = useState({})
  const nextId = useRef(0)
  const activeSessionId = useRef(null)
  const mounted = useRef(true)
  const authRef = useRef({ canEdit, identity })
  const previousIdentity = useRef(identity)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  useEffect(() => {
    authRef.current = { canEdit, identity }
    if (previousIdentity.current !== identity) {
      previousIdentity.current = identity
      activeSessionId.current = null
      setSession(null)
      setFieldErrors({})
      setNotice(null)
    }
    if (!canEdit) setNotice(null)
    if (!canEditReady) {
      activeSessionId.current = null
      setSession(null)
      setFieldErrors({})
    }
  }, [canEdit, canEditReady, identity])

  const openEditor = useCallback(({ field, related = [], anchor }) => {
    if (!canEditReady || saving) return
    const fields = [...new Set([field, ...related])].filter(
      key => Boolean(HOME_CONTENT_FIELD_MAP[key]),
    )
    nextId.current += 1
    activeSessionId.current = nextId.current
    setNotice(null)
    setFieldErrors({})
    setSession({
      id: nextId.current,
      field,
      fields,
      anchor,
    })
  }, [canEditReady, saving])

  const closeEditor = useCallback(() => {
    activeSessionId.current = null
    setSession(null)
    setFieldErrors({})
  }, [])

  const saveValues = useCallback(async values => {
    const authAtStart = { ...authRef.current }
    const sessionId = activeSessionId.current
    let result
    try {
      result = await saveFields(values)
    } catch {
      result = { kind: 'uncertain', status: 0 }
    }

    if (!mounted.current) return result
    const currentAuth = authRef.current
    if (
      !currentAuth.canEdit
      || currentAuth.identity !== authAtStart.identity
    ) {
      return result
    }
    if (result.kind === 'validation') {
      if (activeSessionId.current === sessionId) {
        setFieldErrors(result.fields ?? {})
      }
      return result
    }

    activeSessionId.current = null
    setSession(null)
    setFieldErrors({})
    if (result.kind === 'ok') {
      setNotice({ tone: 'success', text: SUCCESS_MESSAGE })
    } else if (result.kind === 'version_conflict') {
      setNotice({ tone: 'error', text: CONFLICT_MESSAGE })
    } else if (UNCERTAIN_KINDS.has(result.kind)) {
      setNotice({ tone: 'error', text: UNCERTAIN_MESSAGE })
    } else if (ACCESS_ERROR_KINDS.has(result.kind)) {
      if (result.kind === 'anonymous') onSessionExpired?.()
      setNotice({
        tone: 'error',
        text: adminErrorMessage(result.kind),
      })
    } else {
      setNotice({ tone: 'error', text: SAVE_FALLBACK_MESSAGE })
    }
    return result
  }, [saveFields, onSessionExpired])

  const value = useMemo(() => ({
    canEditReady,
    openEditor,
    closeEditor,
    saving,
    fieldErrors,
    saveValues,
  }), [
    canEditReady,
    openEditor,
    closeEditor,
    saving,
    fieldErrors,
    saveValues,
  ])

  return (
    <HomeContentEditorContext.Provider value={value}>
      {children}
      {canEdit && (
        <>
          <EditBar
            canEditReady={canEditReady}
            status={status}
            notice={notice}
            onRetry={reload}
          />
          {session && createPortal(
            <HomeEditorPanel
              key={session.id}
              session={session}
              content={content}
              saving={saving}
              fieldErrors={fieldErrors}
              onSave={saveValues}
              onClose={closeEditor}
            />,
            document.body,
          )}
        </>
      )}
    </HomeContentEditorContext.Provider>
  )
}
