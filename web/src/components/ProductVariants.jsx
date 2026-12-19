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
import {
  SHIPPING_FIELD_NAMES,
  SHIPPING_PROFILE_FIELDS,
  parseShippingInput,
  shippingValueToInput,
} from '../lib/shippingProfile.js'

function shippingOriginals(variant) {
  return Object.fromEntries(
    SHIPPING_FIELD_NAMES.map(field => [field, variant?.[field] ?? null]),
  )
}

function shippingFormValues(variant) {
  return Object.fromEntries(
    SHIPPING_FIELD_NAMES.map(field => [
      field,
      shippingValueToInput(variant?.[field]),
    ]),
  )
}

const BASE_PRICE_MAX = '9999999999.99'

function normalizeSku(value) {
  return value.normalize('NFKC').replace(/\s+/g, '').toUpperCase()
}

function basePriceToInput(value) {
  return value === null || value === undefined ? '' : String(value).replace('.', ',')
}

function formatBasePrice(value) {
  if (value === null || value === undefined) return 'Não definido'
  const [whole, fraction = '00'] = String(value).split('.')
  return `R$ ${whole.replace(/\B(?=(\d{3})+(?!\d))/g, '.')},${fraction}`
}

function parseBasePriceInput(raw) {
  let text = String(raw ?? '').trim()
  if (!text) return null
  if (text.startsWith('R$')) text = text.slice(2).trim()
  if (!text) throw new Error('Informe o preço-base no formato 189,90.')
  if (text.startsWith('-')) {
    throw new Error('O preço-base deve ser maior que zero.')
  }
  if (text.startsWith('+')) {
    throw new Error('Informe o preço-base sem sinal, no formato 189,90.')
  }

  let whole
  let fraction
  if (text.includes(',')) {
    const parts = text.split(',')
    if (parts.length !== 2) {
      throw new Error('Informe o preço-base no formato 189,90.')
    }
    const [rawWhole, rawFraction] = parts
    if (!/^(?:\d+|\d{1,3}(?:\.\d{3})+)$/.test(rawWhole)) {
      throw new Error('Informe o preço-base no formato 189,90.')
    }
    if (!/^\d{1,2}$/.test(rawFraction)) {
      if (/^\d{3,}$/.test(rawFraction)) {
        throw new Error('Use no máximo duas casas decimais.')
      }
      throw new Error('Informe o preço-base no formato 189,90.')
    }
    whole = rawWhole.replace(/\./g, '')
    fraction = rawFraction
  } else {
    if (!/^\d+(?:\.\d+)?$/.test(text)) {
      throw new Error('Informe o preço-base no formato 189,90.')
    }
    const parts = text.split('.')
    if (parts.length > 2) {
      throw new Error('Informe o preço-base no formato 189,90.')
    }
    whole = parts[0]
    fraction = parts[1] ?? ''
    if (fraction.length > 2) {
      throw new Error('Use no máximo duas casas decimais.')
    }
  }

  whole = whole.replace(/^0+(?=\d)/, '') || '0'
  fraction = (fraction + '00').slice(0, 2)
  const canonical = `${whole}.${fraction}`
  if (canonical === '0.00') {
    throw new Error('O preço-base deve ser maior que zero.')
  }
  if (
    canonical.length > BASE_PRICE_MAX.length
    || (
      canonical.length === BASE_PRICE_MAX.length
      && canonical > BASE_PRICE_MAX
    )
  ) {
    throw new Error('O preço-base excede o limite de R$ 9.999.999.999,99.')
  }
  return canonical
}

function sameAttributes(left, right) {
  const leftEntries = Object.entries(left || {})
    .sort(([a], [b]) => a.localeCompare(b))
  const rightEntries = Object.entries(right || {})
    .sort(([a], [b]) => a.localeCompare(b))
  return (
    leftEntries.length === rightEntries.length
    && leftEntries.every(([key, value], index) => (
      key === rightEntries[index][0]
      && value === rightEntries[index][1]
    ))
  )
}

function matchesPersistedVariant(variant, payload) {
  if (!variant) return false
  if (payload.sku !== undefined && variant.sku !== normalizeSku(payload.sku)) {
    return false
  }
  if (payload.label !== undefined && variant.label !== payload.label) {
    return false
  }
  if (
    payload.attributes !== undefined
    && !sameAttributes(variant.attributes, payload.attributes)
  ) {
    return false
  }
  if (
    payload.is_active !== undefined
    && variant.is_active !== payload.is_active
  ) {
    return false
  }
  if (
    payload.base_price !== undefined
    && variant.base_price !== payload.base_price
  ) {
    return false
  }
  for (const field of SHIPPING_FIELD_NAMES) {
    if (payload[field] !== undefined && variant[field] !== payload[field]) {
      return false
    }
  }
  return true
}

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
  const [verifying, setVerifying] = useState(false)
  const [uncertain, setUncertain] = useState(null)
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
    if (pending || verifying || uncertain || disabled) return
    formToken.current += 1
    imageEpoch.current += 1
    focusErrors.current = false
    setForm({
      token: formToken.current,
      id: null,
      sku: '',
      label: '',
      attributes: '',
      base_price: '',
      base_price_original: null,
      ...shippingFormValues(null),
      shipping_original: shippingOriginals(null),
      is_active: true,
      image: null,
    })
    setFormErrors({})
  }

  function startEdit(variant) {
    if (pending || verifying || uncertain || disabled) return
    formToken.current += 1
    imageEpoch.current += 1
    focusErrors.current = false
    setForm({
      token: formToken.current,
      id: variant.id,
      sku: variant.sku,
      label: variant.label,
      attributes: attributesToText(variant.attributes),
      base_price: basePriceToInput(variant.base_price),
      base_price_original: variant.base_price ?? null,
      ...shippingFormValues(variant),
      shipping_original: shippingOriginals(variant),
      is_active: variant.is_active,
      image: variant.image,
    })
    setFormErrors({})
  }

  function closeForm() {
    if (pending || verifying || uncertain) return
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

  async function readCurrentVariantState() {
    try {
      if (typeof onChanged === 'function') {
        const result = await onChanged()
        if (result && typeof result.kind === 'string') return result
      }
      if (typeof refreshProduct === 'function') {
        return await refreshProduct()
      }
    } catch {
      return { kind: 'network', status: 0 }
    }
    return { kind: 'unavailable', status: 0 }
  }

  async function verifyUncertain(uncertainState, token) {
    if (!uncertainState || verifying) return
    setVerifying(true)
    const result = await readCurrentVariantState()
    if (!mounted.current || token !== formToken.current) return
    setVerifying(false)

    if (result.kind !== 'ok') {
      onMessage({
        tone: 'error',
        text:
          'Não foi possível conferir a variante. Use “Verificar variante” '
          + 'para tentar novamente.',
      })
      return
    }

    const variants = Array.isArray(result.product?.variants)
      ? result.product.variants
      : []
    const persisted = uncertainState.action === 'create'
      ? variants.find(
        item => item.sku === normalizeSku(uncertainState.payload.sku),
      )
      : variants.find(item => item.id === uncertainState.variantId)

    if (persisted && matchesPersistedVariant(persisted, uncertainState.payload)) {
      formToken.current = 0
      setUncertain(null)
      setForm(null)
      setFormErrors({})
      onMessage({
        tone: 'success',
        text:
          uncertainState.action === 'create'
            ? 'Variante criada.'
            : 'Variante atualizada.',
      })
      return
    }

    setUncertain(current => (
      current
      && current.action === uncertainState.action
      && current.variantId === uncertainState.variantId
        ? { ...current, checkedAbsent: true }
        : current
    ))
  }

  function resumeEditing() {
    if (pending || verifying) return
    setUncertain(null)
    setFormErrors({})
  }

  async function handleSubmit(event) {
    event.preventDefault()
    if (!form || pending || verifying || uncertain || disabled) return

    const errors = {}
    if (!form.sku.trim()) errors.sku = 'Informe o SKU.'
    if (!form.label.trim()) errors.label = 'Informe o rótulo.'
    let attributes
    try {
      attributes = parseAttributes(form.attributes)
    } catch (error) {
      errors.attributes = error.message
    }
    let basePrice = null
    try {
      basePrice = parseBasePriceInput(form.base_price)
    } catch (error) {
      errors.base_price = error.message
    }
    const shippingPayload = {}
    for (const field of SHIPPING_FIELD_NAMES) {
      try {
        const parsed = parseShippingInput(field, form[field])
        if (form.id) {
          if (parsed !== (form.shipping_original?.[field] ?? null)) {
            shippingPayload[field] = parsed
          }
        } else if (parsed !== null) {
          shippingPayload[field] = parsed
        }
      } catch (error) {
        errors[field] = error.message
      }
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
    if (form.id) {
      if (basePrice !== (form.base_price_original ?? null)) {
        payload.base_price = basePrice
      }
    } else if (basePrice !== null) {
      payload.base_price = basePrice
    }
    Object.assign(payload, shippingPayload)

    const token = form.token
    const action = form.id ? 'update' : 'create'
    const variantId = form.id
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

    const returned = result.kind === 'ok' ? result.variant : null
    const responseMatches = Boolean(
      result.kind === 'ok'
      && (
        action === 'create'
          ? (
            returned?.product_id === product.id
            && returned?.sku === normalizeSku(payload.sku)
          )
          : (
            returned?.id === variantId
            && returned?.product_id === product.id
          )
      ),
    )

    if (responseMatches) {
      formToken.current = 0
      setForm(null)
      setFormErrors({})
      onChanged()
      onMessage({
        tone: 'success',
        text: action === 'create' ? 'Variante criada.' : 'Variante atualizada.',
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
    if (
      result.kind === 'uncertain'
      || result.kind === 'network'
      || result.kind === 'timeout'
      || result.kind === 'invalid_response'
      || result.kind === 'ok'
    ) {
      const nextUncertain = {
        action,
        variantId,
        payload,
        checkedAbsent: false,
      }
      setUncertain(nextUncertain)
      onMessage({
        tone: 'error',
        text:
          'Não foi possível confirmar a variante. Ela pode ter sido salva. '
          + 'Confira o estado atual antes de tentar novamente.',
      })
      await verifyUncertain(nextUncertain, token)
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
  const formBusy = pending || verifying || Boolean(uncertain)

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
              disabled={formBusy}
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
              disabled={formBusy}
            />
          </div>
          <FormField
            id="variant-base-price"
            label="Preço-base (BRL)"
            inputMode="decimal"
            value={form.base_price}
            onChange={event => updateField('base_price', event.target.value)}
            error={fieldText(formErrors.base_price)}
            hint="Opcional. Ex.: 189,90. Vazio mantém a variante como rascunho sem preço."
            maxLength="20"
            disabled={formBusy}
            autoComplete="off"
          />
          {form.base_price !== '' && !uncertain && (
            <button
              className="account-secondary variant-price-clear"
              type="button"
              onClick={() => updateField('base_price', '')}
              disabled={formBusy}
            >
              Limpar preço
            </button>
          )}
          <fieldset className="listing-shipping-profile">
            <legend>Expedição</legend>
            <p className="field-hint">
              Informe peso e dimensões da unidade já protegida para envio.
              Não são medidas da faca nua. Preencha os quatro campos para
              liberar a compra.
            </p>
            {[
              ['shipping_weight_kg', 'shipping_length_cm'],
              ['shipping_width_cm', 'shipping_height_cm'],
            ].map((pair, index) => (
              <div className="field-row" key={index}>
                {pair.map(field => (
                  <FormField
                    key={field}
                    id={`variant-${field}`}
                    label={SHIPPING_PROFILE_FIELDS[field].label}
                    inputMode="decimal"
                    value={form[field] ?? ''}
                    onChange={event => updateField(field, event.target.value)}
                    error={fieldText(formErrors[field])}
                    maxLength="20"
                    disabled={formBusy}
                    autoComplete="off"
                  />
                ))}
              </div>
            ))}
          </fieldset>
          <FormField
            id="variant-attributes"
            label="Atributos"
            as="textarea"
            rows="3"
            value={form.attributes}
            onChange={event => updateField('attributes', event.target.value)}
            error={fieldText(formErrors.attributes)}
            hint="Opcional. Uma linha por atributo, no formato chave: valor."
            disabled={formBusy}
          />
          <label className="field field--check">
            <input
              type="checkbox"
              checked={form.is_active}
              onChange={event => updateField('is_active', event.target.checked)}
              disabled={formBusy}
            />
            Variante ativa
          </label>

          {form.id && (
            <ProductImageField
              id="variant-image"
              label={`Imagem da variante ${form.sku}`}
              image={form.image}
              disabled={formBusy}
              recoveryKey={imageRecoveryKey(userId, product.id, form.id)}
              onUpload={uploadImage}
              onRefresh={refreshProduct ? refreshVariantImage : undefined}
            />
          )}

          {uncertain && (
            <div className="variant-recovery" role="status">
              <p>
                {uncertain.checkedAbsent
                  ? 'A leitura não confirmou os dados enviados. Nenhum '
                    + 'reenvio automático foi feito.'
                  : 'A gravação desta variante ainda não foi confirmada.'}
              </p>
              {uncertain.checkedAbsent ? (
                <button
                  className="account-secondary"
                  type="button"
                  onClick={resumeEditing}
                  disabled={pending || verifying}
                >
                  Voltar a editar
                </button>
              ) : (
                <button
                  className="account-secondary"
                  type="button"
                  onClick={() => verifyUncertain(uncertain, form.token)}
                  disabled={verifying}
                >
                  {verifying ? 'Verificando…' : 'Verificar variante'}
                </button>
              )}
            </div>
          )}

          <div className="account-actions">
            <button
              className="account-secondary"
              type="button"
              onClick={closeForm}
              disabled={formBusy}
            >
              Cancelar
            </button>
            <button
              className="account-submit"
              type="submit"
              disabled={formBusy}
            >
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
            <span>Preço-base</span>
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
              <p className="variant-price">
                {formatBasePrice(variant.base_price)}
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
