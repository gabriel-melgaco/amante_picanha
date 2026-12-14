import { useEffect, useRef, useState } from 'react'
import {
  createVariant,
  updateVariant,
  uploadVariantImage,
} from '../api/managementProducts.js'
import FormField from './FormField.jsx'
import ProductImageField from './ProductImageField.jsx'
import StockMovementDialog from './StockMovementDialog.jsx'
import { adminErrorMessage, fieldText } from './managementMessages.js'
import { imageRecoveryKey } from '../lib/adminRecovery.js'

function attributesToText(attributes) {
  return Object.entries(attributes || {})
    .map(([key, value]) => `${key}: ${value}`)
    .join('\n')
}

function parseAttributes(text) {
  const attributes = {}
  for (const rawLine of text.split('\n')) {
    const line = rawLine.trim()
    if (!line) continue
    const index = line.indexOf(':')
    if (index <= 0) {
      throw new Error('Use "chave: valor" em cada linha.')
    }
    const key = line.slice(0, index).trim()
    const value = line.slice(index + 1).trim()
    if (!key) throw new Error('Use "chave: valor" em cada linha.')
    attributes[key] = value
  }
  return attributes
}

export default function ProductVariants({
  userId,
  product,
  disabled = false,
  onChanged,
  refreshProduct,
  onMessage,
}) {
  const [form, setForm] = useState(null)
  const [formErrors, setFormErrors] = useState({})
  const [pending, setPending] = useState(false)
  const [stock, setStock] = useState(null)
  const formToken = useRef(0)
  const imageEpoch = useRef(0)
  const formRef = useRef(null)
  const focusErrors = useRef(false)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    if (!focusErrors.current || !Object.keys(formErrors).length) return
    focusErrors.current = false
    formRef.current?.querySelector('[aria-invalid="true"]')?.focus()
  }, [formErrors])

  useEffect(() => {
    if (!form?.id) return
    const current = product.variants.find(variant => variant.id === form.id)
    if (!current) return
    setForm(currentForm => (
      currentForm
      && currentForm.id === current.id
      && (currentForm.image?.id ?? null) !== (current.image?.id ?? null)
        ? { ...currentForm, image: current.image }
        : currentForm
    ))
  }, [product, form?.id])


  function startCreate() {
    if (pending || disabled) return
    formToken.current += 1
    imageEpoch.current += 1
    focusErrors.current = false
    setForm({
      token: formToken.current,
      id: null,
      sku: '',
      label: '',
      attributes: '',
      is_active: true,
      image: null,
    })
    setFormErrors({})
  }

  function startEdit(variant) {
    if (pending || disabled) return
    formToken.current += 1
    imageEpoch.current += 1
    focusErrors.current = false
    setForm({
      token: formToken.current,
      id: variant.id,
      sku: variant.sku,
      label: variant.label,
      attributes: attributesToText(variant.attributes),
      is_active: variant.is_active,
      image: variant.image,
    })
    setFormErrors({})
  }

  function closeForm() {
    if (pending) return
    formToken.current = 0
    imageEpoch.current += 1
    focusErrors.current = false
    setForm(null)
    setFormErrors({})
  }

  function updateField(field, value) {
    setForm(current => (current ? { ...current, [field]: value } : current))
    setFormErrors(current => {
      if (!current[field]) return current
      const next = { ...current }
      delete next[field]
      return next
    })
  }

  async function handleSubmit(event) {
    event.preventDefault()
    if (!form || pending || disabled) return

    const errors = {}
    if (!form.sku.trim()) errors.sku = 'Informe o SKU.'
    if (!form.label.trim()) errors.label = 'Informe o rótulo.'
    let attributes
    try {
      attributes = parseAttributes(form.attributes)
    } catch (error) {
      errors.attributes = error.message
    }
    if (Object.keys(errors).length) {
      focusErrors.current = true
      setFormErrors(errors)
      return
    }

    const payload = {
      sku: form.sku.trim(),
      label: form.label.trim(),
      attributes,
      is_active: form.is_active,
    }
    const token = form.token
    setPending(true)
    setFormErrors({})
    let result
    try {
      result = form.id
        ? await updateVariant(product.id, form.id, payload)
        : await createVariant(product.id, payload)
    } catch {
      result = { kind: 'uncertain', status: 0 }
    }
    if (!mounted.current || token !== formToken.current) return
    setPending(false)

    if (result.kind === 'ok') {
      formToken.current = 0
      setForm(null)
      setFormErrors({})
      onChanged()
      onMessage({
        tone: 'success',
        text: form.id ? 'Variante atualizada.' : 'Variante criada.',
      })
      return
    }
    if (result.kind === 'aborted') return
    if (result.kind === 'validation') {
      focusErrors.current = true
      setFormErrors(result.fields ?? {})
      return
    }
    if (result.kind === 'sku_conflict') {
      setFormErrors({
        sku: fieldText(result.fields?.sku) || 'Este SKU já está em uso.',
      })
      return
    }
    if (result.kind === 'uncertain' || result.kind === 'network'
      || result.kind === 'timeout') {
      onChanged()
      onMessage({
        tone: 'error',
        text:
          'Não foi possível confirmar a variante. Ela pode ter sido salva. '
          + 'Confira a lista antes de tentar de novo.',
      })
      return
    }
    onMessage({ tone: 'error', text: adminErrorMessage(result.kind) })
  }

  async function uploadImage(file, operationId) {
    const requestedProductId = product.id
    const requestedVariantId = form.id
    const requestedToken = form.token
    const epoch = imageEpoch.current + 1
    imageEpoch.current = epoch
    const result = await uploadVariantImage(
      requestedProductId, requestedVariantId, file, operationId,
    )
    if (
      result.kind === 'ok'
      && mounted.current
      && imageEpoch.current === epoch
      && formToken.current === requestedToken
    ) {
      setForm(current => (
        current
        && current.id === requestedVariantId
          ? { ...current, image: result.image }
          : current
      ))
      onChanged()
    }
    return result
  }

  async function refreshVariantImage() {
    if (!refreshProduct || !form?.id) return { kind: 'idle', status: 0 }
    const requestedId = form.id
    const requestedToken = form.token
    const result = await refreshProduct()
    if (!mounted.current || formToken.current !== requestedToken) {
      return { kind: 'aborted', status: 0 }
    }
    if (result.kind !== 'ok') return result
    const variant = result.product.variants.find(item => item.id === requestedId)
    if (!variant) return { kind: 'not_found', status: 404 }
    return { kind: 'ok', image: variant.image }
  }

  function openStock(variant, tab = 'move') {
    if (pending || disabled) return
    setStock({ variantId: variant.id, tab })
  }

  const stockVariant = stock
    ? product.variants.find(variant => variant.id === stock.variantId)
    : null

  return (
    <section className="variant-panel" aria-labelledby="variants-title">
      <div className="account-toolbar">
        <div>
          <h3 id="variants-title">Variantes</h3>
          <p className="field-hint">
            Cada variante tem SKU e saldo próprios. O produto não tem estoque agregado.
          </p>
        </div>
        <button
          className="account-submit"
          type="button"
          onClick={startCreate}
          disabled={pending || disabled || Boolean(form)}
        >
          Adicionar variante
        </button>
      </div>

      {form && (
        <form
          className="account-form variant-form"
          onSubmit={handleSubmit}
          ref={formRef}
          noValidate
        >
          <div className="field-row">
            <FormField
              id="variant-sku"
              label="SKU"
              value={form.sku}
              onChange={event => updateField('sku', event.target.value)}
              error={fieldText(formErrors.sku)}
              hint="Único, sem espaços. Ex.: HEI-9."
              maxLength="64"
              disabled={pending}
              autoComplete="off"
            />
            <FormField
              id="variant-label"
              label="Rótulo"
              value={form.label}
              onChange={event => updateField('label', event.target.value)}
              error={fieldText(formErrors.label)}
              hint="Ex.: 9 polegadas."
              maxLength="80"
              disabled={pending}
            />
          </div>
          <FormField
            id="variant-attributes"
            label="Atributos"
            as="textarea"
            rows="3"
            value={form.attributes}
            onChange={event => updateField('attributes', event.target.value)}
            error={fieldText(formErrors.attributes)}
            hint="Opcional. Uma linha por atributo, no formato chave: valor."
            disabled={pending}
          />
          <label className="field field--check">
            <input
              type="checkbox"
              checked={form.is_active}
              onChange={event => updateField('is_active', event.target.checked)}
              disabled={pending}
            />
            Variante ativa
          </label>

          {form.id && (
            <ProductImageField
              id="variant-image"
              label={`Imagem da variante ${form.sku}`}
              image={form.image}
              disabled={pending}
              recoveryKey={imageRecoveryKey(userId, product.id, form.id)}
              onUpload={uploadImage}
              onRefresh={refreshProduct ? refreshVariantImage : undefined}
            />
          )}

          <div className="account-actions">
            <button
              className="account-secondary"
              type="button"
              onClick={closeForm}
              disabled={pending}
            >
              Cancelar
            </button>
            <button className="account-submit" type="submit" disabled={pending}>
              {pending ? 'Salvando…' : form.id ? 'Salvar variante' : 'Criar variante'}
            </button>
          </div>
        </form>
      )}

      {product.variants.length === 0 ? (
        <p className="account-pending">
          Nenhuma variante cadastrada. O produto pode ficar sem variante, mas
          nenhuma movimentação de estoque existe sem uma.
        </p>
      ) : (
        <div className="variant-table">
          <div className="variant-table-header" aria-hidden="true">
            <span>SKU / rótulo</span>
            <span>Atributos</span>
            <span>Saldo</span>
            <span>Situação</span>
            <span>Ações</span>
          </div>
          {product.variants.map(variant => (
            <div className="variant-row" key={variant.id}>
              <div className="variant-identity">
                <strong>{variant.sku}</strong>
                <span>{variant.label}</span>
                {variant.image && (
                  <img
                    className="variant-thumb"
                    src={variant.image.url}
                    alt=""
                    width="48"
                    height="48"
                  />
                )}
              </div>
              <p className="variant-attributes">
                {Object.entries(variant.attributes || {}).length
                  ? Object.entries(variant.attributes)
                    .map(([key, value]) => `${key}: ${value}`)
                    .join(' · ')
                  : '—'}
              </p>
              <p className="variant-stock">
                <strong>{variant.stock_quantity}</strong>
                <span>un.</span>
              </p>
              <span
                className={
                  variant.is_active
                    ? 'category-badge category-badge--active'
                    : 'category-badge category-badge--inactive'
                }
              >
                {variant.is_active ? 'Ativa' : 'Inativa'}
              </span>
              <div className="variant-actions">
                <button
                  className="account-secondary"
                  type="button"
                  onClick={() => startEdit(variant)}
                  disabled={pending || disabled || Boolean(form)}
                >
                  Editar
                </button>
                <button
                  className="account-secondary"
                  type="button"
                  onClick={() => openStock(variant, 'move')}
                  disabled={pending || disabled}
                >
                  Movimentar
                </button>
                <button
                  className="account-secondary"
                  type="button"
                  onClick={() => openStock(variant, 'history')}
                  disabled={pending || disabled}
                >
                  Histórico
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {stock && stockVariant && (
        <StockMovementDialog
          userId={userId}
          productId={product.id}
          variant={stockVariant}
          initialTab={stock.tab}
          onClose={() => setStock(null)}
          onChanged={onChanged}
          onMessage={onMessage}
        />
      )}
    </section>
  )
}
