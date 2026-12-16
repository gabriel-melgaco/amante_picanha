import { useEffect, useRef, useState } from 'react'
import { newOperationId } from '../api/managementProducts.js'
import {
  clearRecovery,
  readRecovery,
  writeRecovery,
} from '../lib/adminRecovery.js'
import AuthAlert from './AuthAlert.jsx'
import { adminErrorMessage, fieldText } from './managementMessages.js'

function restoredMessage() {
  return (
    'Há um envio anterior não confirmado para este item. Após recarregar, '
    + 'o arquivo original não está mais disponível. Consulte a imagem atual '
    + 'e só inicie outro envio explicitamente depois de conferir o estado.'
  )
}

function validStoredRecovery(value) {
  if (!value || typeof value !== 'object') return null
  if (typeof value.operationId !== 'string') return null
  return value
}

export default function ProductImageField({
  id,
  label,
  image,
  disabled = false,
  recoveryKey,
  onUpload,
  onRefresh,
}) {
  const [storedRecovery] = useState(
    () => validStoredRecovery(readRecovery(recoveryKey)),
  )
  const [file, setFile] = useState(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState(
    () => (storedRecovery ? restoredMessage() : null),
  )
  const [success, setSuccess] = useState(null)
  const [recovery, setRecovery] = useState(
    () => (storedRecovery ? 'restored' : null),
  )
  const [confirmNew, setConfirmNew] = useState(false)
  const [stateChecked, setStateChecked] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const operation = useRef(storedRecovery?.operationId ?? null)
  const submittedFile = useRef(null)
  const input = useRef(null)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  const frozen = recovery !== null
  const restored = recovery === 'restored'

  function choose(event) {
    if (disabled || pending || frozen) return
    const selected = event.target.files?.[0] ?? null
    submittedFile.current = null
    setFile(selected)
    setError(null)
    setSuccess(null)
  }

  function finishOperation() {
    if (!clearRecovery(recoveryKey).ok) return false
    operation.current = null
    submittedFile.current = null
    setFile(null)
    setRecovery(null)
    setConfirmNew(false)
    setStateChecked(false)
    setError(null)
    setSuccess(null)
    if (input.current) input.current.value = ''
    return true
  }

  const storageError = (
    'Não foi possível salvar o recibo de recuperação no armazenamento '
    + 'desta sessão. Nada foi enviado nesta tentativa. Libere o '
    + 'armazenamento e tente novamente.'
  )
  const cleanupError = (
    'O marcador local de recuperação não pôde ser removido. Use '
    + '“Verificar envio” para tentar novamente.'
  )

  async function refreshState() {
    if (!onRefresh || refreshing) return
    setRefreshing(true)
    setError(null)
    setSuccess(null)
    let result
    try {
      result = await onRefresh()
    } catch {
      result = { kind: 'network', status: 0 }
    }
    if (!mounted.current) return
    setRefreshing(false)

    if (result?.kind !== 'ok') {
      setStateChecked(false)
      setError(
        result?.kind === 'aborted'
          ? 'A consulta não foi concluída. Nenhum novo envio foi liberado.'
          : adminErrorMessage(result?.kind),
      )
      return
    }

    setStateChecked(true)
    if (result.image?.operation_id === operation.current) {
      if (finishOperation()) {
        setSuccess(
          'Envio confirmado: a imagem atual corresponde à operação pendente.',
        )
      } else {
        setRecovery('uncertain')
        setSuccess(
          'Envio confirmado: a imagem atual corresponde à operação pendente.',
        )
        setError(cleanupError)
      }
      return
    }
    setError(
      'A imagem atual não corresponde à operação pendente. Se o envio '
      + 'original ainda estiver em andamento, aguarde e consulte novamente. '
      + 'Só inicie outro envio após confirmar explicitamente o estado.',
    )
  }

  async function submit() {
    if (!file || pending || disabled) return
    if (recovery === 'conflict' || recovery === 'replaced') return
    const wasRecovery = recovery !== null
    operation.current ||= newOperationId()
    submittedFile.current ||= file
    const uploadFile = submittedFile.current
    const persisted = writeRecovery(recoveryKey, {
      operationId: operation.current,
      fileName: uploadFile.name,
    })
    if (!persisted.ok) {
      setError(storageError)
      setSuccess(null)
      return
    }
    setPending(true)
    setError(null)
    setSuccess(null)
    setConfirmNew(false)
    let result
    try {
      result = await onUpload(uploadFile, operation.current)
    } catch {
      result = { kind: 'uncertain' }
    }
    if (!mounted.current) return
    setPending(false)

    if (result.kind === 'ok') {
      if (finishOperation()) {
        setSuccess('Imagem enviada.')
      } else {
        setRecovery('uncertain')
        setSuccess('Imagem confirmada.')
        setError(cleanupError)
      }
      return
    }
    if (result.kind === 'aborted') return
    if (
      result.kind === 'uncertain'
      || result.kind === 'network'
      || result.kind === 'timeout'
      || result.kind === 'invalid_response'
    ) {
      setRecovery('uncertain')
      setStateChecked(false)
      setError(
        'Não foi possível confirmar o envio. A imagem pode ter sido salva. '
        + 'O arquivo e a operação originais estão preservados; use '
        + '“Verificar envio” para repetir exatamente a mesma operação.',
      )
      return
    }
    if (result.kind === 'operation_conflict') {
      setRecovery('conflict')
      setStateChecked(false)
      setError(
        'Esta operação já foi usada com outra imagem. O envio não foi '
        + 'confirmado. Consulte a imagem atual e inicie um novo envio '
        + 'explicitamente se necessário.',
      )
      return
    }
    if (result.kind === 'image_replaced') {
      setRecovery('replaced')
      setStateChecked(false)
      setError(
        'A imagem anterior foi substituída por outra imagem. A imagem atual '
        + 'pode ser diferente deste arquivo. Consulte o estado atual e '
        + 'inicie um novo envio explicitamente se necessário.',
      )
      return
    }

    const fail = message => {
      if (wasRecovery || finishOperation()) {
        setError(message)
        return
      }
      setRecovery('uncertain')
      setError(`${message} ${cleanupError}`)
    }
    if (result.kind === 'validation') {
      fail(
        fieldText(result.fields?.image)
        || 'Envie uma imagem JPEG, PNG ou WebP válida.',
      )
      return
    }
    if (result.kind === 'storage_unavailable') {
      fail('O armazenamento de imagens está indisponível. Tente de novo.')
      return
    }
    if (result.kind === 'payload_too_large') {
      fail('A imagem deve ter no máximo 10 MB.')
      return
    }
    fail('Não foi possível enviar a imagem.')
  }

  const newDisabled = (
    pending
    || disabled
    || refreshing
    || (Boolean(onRefresh) && !stateChecked)
  )

  return (
    <div className="product-image-field">
      <span className="product-image-field__label">{label}</span>
      <div className="product-image-field__body">
        <div className="product-image-field__frame">
          {image ? (
            <img
              src={image.url}
              alt={label}
              width={image.width}
              height={image.height}
            />
          ) : (
            <span className="product-image-field__empty">Sem imagem</span>
          )}
        </div>
        <div className="product-image-field__controls">
          <label className="product-image-field__file" htmlFor={id}>
            Escolher arquivo
          </label>
          <input
            ref={input}
            id={id}
            type="file"
            accept="image/jpeg,image/png,image/webp"
            onChange={choose}
            disabled={disabled || pending || frozen}
          />
          {file && (
            <p className="field-hint" aria-live="polite">{file.name}</p>
          )}
          {restored && (
            <p className="field-hint">
              O arquivo original não pode ser recuperado após recarregar.
            </p>
          )}
          {!frozen && (
            <button
              className="account-secondary"
              type="button"
              onClick={submit}
              disabled={!file || pending || disabled}
            >
              {pending ? 'Enviando…' : 'Enviar imagem'}
            </button>
          )}
          {frozen && (
            <>
              {recovery === 'uncertain' && file && (
                <button
                  className="account-secondary"
                  type="button"
                  onClick={submit}
                  disabled={pending || disabled}
                >
                  Verificar envio
                </button>
              )}
              {onRefresh && (
                <button
                  className="account-secondary"
                  type="button"
                  onClick={refreshState}
                  disabled={pending || disabled || refreshing}
                >
                  {refreshing ? 'Consultando…' : 'Consultar estado'}
                </button>
              )}
              <button
                className="account-secondary"
                type="button"
                onClick={() => {
                  setConfirmNew(true)
                  setError(null)
                }}
                disabled={newDisabled}
              >
                Iniciar novo envio
              </button>
            </>
          )}
          {confirmNew && (
            <div className="image-recovery-confirm">
              <p>
                Confirme que você consultou a imagem atual. O envio anterior
                pode ter sido salvo; iniciar outro usa uma nova operação.
              </p>
              <div className="account-actions">
                <button
                  className="account-secondary"
                  type="button"
                  onClick={() => setConfirmNew(false)}
                  disabled={pending}
                >
                  Cancelar
                </button>
                <button
                  className="account-submit"
                  type="button"
                  onClick={() => {
                    if (finishOperation()) return
                    setSuccess(null)
                    setError(cleanupError)
                  }}
                  disabled={pending}
                >
                  Confirmar novo envio
                </button>
              </div>
            </div>
          )}
          <p className="field-hint">JPEG, PNG ou WebP · até 10 MB.</p>
        </div>
      </div>
      {error && <AuthAlert tone="error">{error}</AuthAlert>}
      {success && <AuthAlert tone="success">{success}</AuthAlert>}
    </div>
  )
}
