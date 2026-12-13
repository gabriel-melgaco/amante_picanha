import { useEffect, useRef, useState } from 'react'
import { newOperationId } from '../api/managementProducts.js'
import AuthAlert from './AuthAlert.jsx'
import { fieldText } from './managementMessages.js'

export default function ProductImageField({
  id,
  label,
  image,
  disabled = false,
  onUpload,
  onRefresh,
}) {
  const [file, setFile] = useState(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState(null)
  const [success, setSuccess] = useState(null)
  const [recovery, setRecovery] = useState(null)
  const [confirmNew, setConfirmNew] = useState(false)
  const operation = useRef(null)
  const submittedFile = useRef(null)
  const input = useRef(null)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  const frozen = recovery !== null

  function choose(event) {
    if (disabled || pending || frozen) return
    const selected = event.target.files?.[0] ?? null
    submittedFile.current = null
    setFile(selected)
    setError(null)
    setSuccess(null)
  }

  function resetOperation() {
    operation.current = null
    submittedFile.current = null
    setFile(null)
    setRecovery(null)
    setConfirmNew(false)
    setError(null)
    setSuccess(null)
    if (input.current) input.current.value = ''
  }

  async function refreshState() {
    if (!onRefresh) return
    await onRefresh()
    if (!mounted.current) return
    setSuccess(
      'Consulta solicitada. Aguarde a atualização da imagem atual '
      + 'antes de iniciar outro envio.',
    )
  }

  async function submit() {
    if (!file || pending || disabled) return
    if (recovery === 'conflict' || recovery === 'replaced') return
    operation.current ||= newOperationId()
    submittedFile.current ||= file
    const uploadFile = submittedFile.current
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
      resetOperation()
      setSuccess('Imagem enviada.')
      return
    }
    if (result.kind === 'aborted') return
    if (
      result.kind === 'uncertain'
      || result.kind === 'network'
      || result.kind === 'timeout'
    ) {
      setRecovery('uncertain')
      setError(
        'Não foi possível confirmar o envio. A imagem pode ter sido salva. '
        + 'O arquivo e a operação originais estão preservados; use '
        + '“Verificar envio” para repetir exatamente a mesma operação.',
      )
      return
    }
    if (result.kind === 'operation_conflict') {
      setRecovery('conflict')
      setError(
        'Esta operação já foi usada com outra imagem. O envio não foi '
        + 'confirmado. Consulte a imagem atual e inicie um novo envio '
        + 'explicitamente se necessário.',
      )
      return
    }
    if (result.kind === 'image_replaced') {
      setRecovery('replaced')
      setError(
        'A imagem anterior foi substituída por outra imagem. A imagem atual '
        + 'pode ser diferente deste arquivo. Consulte o estado atual e '
        + 'inicie um novo envio explicitamente se necessário.',
      )
      return
    }

    resetOperation()
    if (result.kind === 'validation') {
      setError(
        fieldText(result.fields?.image)
        || 'Envie uma imagem JPEG, PNG ou WebP válida.',
      )
      return
    }
    if (result.kind === 'storage_unavailable') {
      setError('O armazenamento de imagens está indisponível. Tente de novo.')
      return
    }
    if (result.kind === 'payload_too_large') {
      setError('A imagem deve ter no máximo 5 MB.')
      return
    }
    setError('Não foi possível enviar a imagem.')
  }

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
              {recovery === 'uncertain' && (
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
                  disabled={pending || disabled}
                >
                  Consultar estado
                </button>
              )}
              <button
                className="account-secondary"
                type="button"
                onClick={() => {
                  setConfirmNew(true)
                  setError(null)
                }}
                disabled={pending || disabled}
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
                  onClick={resetOperation}
                  disabled={pending}
                >
                  Confirmar novo envio
                </button>
              </div>
            </div>
          )}
          <p className="field-hint">JPEG, PNG ou WebP · até 5 MB.</p>
        </div>
      </div>
      {error && <AuthAlert tone="error">{error}</AuthAlert>}
      {success && <AuthAlert tone="success">{success}</AuthAlert>}
    </div>
  )
}
