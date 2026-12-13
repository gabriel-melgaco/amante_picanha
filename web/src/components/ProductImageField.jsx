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
}) {
  const [file, setFile] = useState(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState(null)
  const [success, setSuccess] = useState(null)
  const [uncertain, setUncertain] = useState(false)
  const operation = useRef(null)
  const input = useRef(null)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  function choose(event) {
    const selected = event.target.files?.[0] ?? null
    setFile(selected)
    setError(null)
    setSuccess(null)
  }

  async function submit() {
    if (!file || pending || disabled) return
    operation.current ||= newOperationId()
    setPending(true)
    setError(null)
    setSuccess(null)
    setUncertain(false)
    let result
    try {
      result = await onUpload(file, operation.current)
    } catch {
      result = { kind: 'uncertain' }
    }
    if (!mounted.current) return
    setPending(false)

    if (result.kind === 'ok') {
      setFile(null)
      operation.current = null
      setUncertain(false)
      if (input.current) input.current.value = ''
      setSuccess('Imagem enviada.')
      return
    }
    if (result.kind === 'aborted') return
    if (
      result.kind === 'uncertain'
      || result.kind === 'network'
      || result.kind === 'timeout'
    ) {
      setUncertain(true)
      setError(
        'Não foi possível confirmar o envio. A imagem pode ter sido salva. '
        + 'Use “Verificar envio” para repetir a mesma operação.',
      )
      return
    }
    operation.current = null
    setUncertain(false)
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
            disabled={disabled || pending}
          />
          {file && (
            <p className="field-hint" aria-live="polite">{file.name}</p>
          )}
          <button
            className="account-secondary"
            type="button"
            onClick={submit}
            disabled={!file || pending || disabled}
          >
            {pending
              ? 'Enviando…'
              : uncertain
                ? 'Verificar envio'
                : 'Enviar imagem'}
          </button>
          <p className="field-hint">JPEG, PNG ou WebP · até 5 MB.</p>
        </div>
      </div>
      {error && <AuthAlert tone="error">{error}</AuthAlert>}
      {success && <AuthAlert tone="success">{success}</AuthAlert>}
    </div>
  )
}
