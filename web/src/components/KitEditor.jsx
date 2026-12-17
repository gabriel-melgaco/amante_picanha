import { useEffect, useRef, useState } from 'react'
import { fetchManagedCategories } from '../api/categories.js'
import { fetchProduct, fetchProducts, newOperationId } from '../api/managementProducts.js'
import {
  confirmKitAction,
  confirmKitCreate,
  confirmKitUpdate,
  createKit,
  fetchKit,
  runKitAction,
  updateKit,
  uploadKitImage,
  validKitPrice,
} from '../api/managementKits.js'
import {
  fromDateTimeLocal,
  normalizePriceInput,
  toDateTimeLocal,
} from '../lib/listingForm.js'
import {
  clearKitPending,
  kitPendingMatches,
  loadKitPending,
  saveKitPending,
} from '../lib/kitPending.js'
import AuthAlert from './AuthAlert.jsx'
import FormField from './FormField.jsx'
import { adminErrorMessage, fieldText } from './managementMessages.js'

const ACTION_MESSAGES = {
  publish: 'Kit publicado.',
  pause: 'Kit pausado.',
  resume: 'Kit retomado.',
  end: 'Kit encerrado.',
}

function emptyForm() {
  return {
    title: '',
    description: '',
    category: '',
    price: '',
    starts_at: '',
    ends_at: '',
    featured: false,
    sort_order: '0',
    items: [],
  }
}

function formFromKit(kit) {
  return {
    title: kit.title ?? '',
    description: kit.description ?? '',
    category: kit.category?.id ?? '',
    price: kit.price ?? '',
    starts_at: toDateTimeLocal(kit.starts_at),
    ends_at: toDateTimeLocal(kit.ends_at),
    featured: Boolean(kit.featured),
    sort_order: String(kit.sort_order ?? 0),
    items: (kit.items ?? []).map(item => ({
      variant_id: item.variant_id,
      sku: item.sku,
      label: item.label,
      product_name: item.product_name,
      quantity: String(item.quantity),
      sort_order: item.sort_order,
    })),
  }
}

function itemKey(item) {
  return item.variant_id ?? `new-${item.sku}-${item.label}`
}

export default function KitEditor({
  kitId = null,
  userId = null,
  initialPending = null,
  onChanged,
  onBusyChange,
  onPendingChange,
}) {
  const [restored] = useState(() => {
    const candidate = initialPending ?? loadKitPending(userId)
    return kitPendingMatches(candidate, kitId) ? candidate : null
  })
  const [, setPendingRecord] = useState(restored)
  const [uncertain, setUncertain] = useState(restored)
  const [reconciled, setReconciled] = useState(false)
  const [receiptConfirmed, setReceiptConfirmed] = useState(false)
  const [reconciling, setReconciling] = useState(false)
  const [kit, setKit] = useState(restored?.listing ?? null)
  const [form, setForm] = useState(
    () => restored?.form ? { ...emptyForm(), ...restored.form } : emptyForm(),
  )
  const [status, setStatus] = useState(
    restored ? 'ready' : (kitId ? 'loading' : 'ready'),
  )
  const [loadError, setLoadError] = useState(null)
  const [dirty, setDirty] = useState(false)
  const [categories, setCategories] = useState([])
  const [products, setProducts] = useState([])
  const [productsStatus, setProductsStatus] = useState('loading')
  const [productsError, setProductsError] = useState(null)
  const [productsMeta, setProductsMeta] = useState({
    count: 0,
    page: 1,
    pages: 0,
  })
  const [productQuery, setProductQuery] = useState('')
  const [appliedProductQuery, setAppliedProductQuery] = useState('')
  const [productPage, setProductPage] = useState(1)
  const [productAttempt, setProductAttempt] = useState(0)
  const [pickerProduct, setPickerProduct] = useState('')
  const [pickedProduct, setPickedProduct] = useState(null)
  const [pickerVariants, setPickerVariants] = useState([])
  const [pickerVariant, setPickerVariant] = useState('')
  const [pickerQuantity, setPickerQuantity] = useState('1')
  const [fieldErrors, setFieldErrors] = useState({})
  const [alert, setAlert] = useState(null)
  const [pending, setPending] = useState(false)
  const [uploadAlert, setUploadAlert] = useState(null)
  const [uploadBusy, setUploadBusy] = useState(false)
  const [imageFile, setImageFile] = useState(null)
  const [uploadOperation, setUploadOperation] = useState(null)
  const imageInput = useRef(null)
  const productRequest = useRef(null)
  const pickerToken = useRef(0)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    onBusyChange?.(pending || uploadBusy)
  }, [pending, uploadBusy, onBusyChange])

  useEffect(() => {
    const controller = new AbortController()
    fetchManagedCategories({ signal: controller.signal }).then(
      result => {
        if (controller.signal.aborted || !mounted.current) return
        if (result.kind === 'ok') {
          setCategories(result.categories)
        }
      },
      () => {},
    )
    return () => controller.abort()
  }, [])

  useEffect(() => {
    productRequest.current?.abort()
    const controller = new AbortController()
    productRequest.current = controller
    setProductsStatus(current => (
      current === 'ready' ? 'refreshing' : 'loading'
    ))
    setProductsError(null)
    fetchProducts({
      q: appliedProductQuery,
      page: productPage,
      pageSize: 20,
      signal: controller.signal,
    }).then(
      result => {
        if (controller.signal.aborted || !mounted.current) return
        if (result.kind === 'ok') {
          const pages = Number.isInteger(result.pages) ? result.pages : 0
          if (result.products.length === 0 && productPage > 1) {
            setProductPage(
              Math.max(1, Math.min(productPage - 1, pages || 1)),
            )
            return
          }
          setProducts(result.products)
          setProductsMeta({
            count: Number.isInteger(result.count)
              ? result.count
              : result.products.length,
            page: Number.isInteger(result.page) ? result.page : 1,
            pages: Number.isInteger(result.pages) ? result.pages : 1,
          })
          setProductsStatus('ready')
          return
        }
        if (result.kind === 'aborted') return
        setProductsError(result)
        setProductsStatus(current => (
          current === 'loading' ? 'error' : 'ready'
        ))
      },
      () => {
        if (controller.signal.aborted || !mounted.current) return
        setProductsError({ kind: 'network' })
        setProductsStatus(current => (
          current === 'loading' ? 'error' : 'ready'
        ))
      },
    )
    return () => controller.abort()
  }, [appliedProductQuery, productPage, productAttempt])

  useEffect(() => {
    if (!kitId || restored) return undefined
    const controller = new AbortController()
    setStatus('loading')
    fetchKit(kitId, { signal: controller.signal }).then(
      result => {
        if (controller.signal.aborted || !mounted.current) return
        if (result.kind === 'ok') {
          setKit(result.listing)
          setForm(formFromKit(result.listing))
          setStatus('ready')
          setLoadError(null)
          return
        }
        if (result.kind === 'aborted') return
        setLoadError(result.kind)
        setStatus('error')
      },
      () => {
        if (controller.signal.aborted) return
        setLoadError('network')
        setStatus('error')
      },
    )
    return () => controller.abort()
  }, [kitId, restored])

  function update(field, value) {
    setForm(current => ({ ...current, [field]: value }))
    setDirty(true)
    setFieldErrors(current => {
      if (!current[field]) return current
      const next = { ...current }
      delete next[field]
      return next
    })
  }

  async function chooseProduct(productId) {
    const token = pickerToken.current + 1
    pickerToken.current = token
    setPickerProduct(productId)
    setPickerVariants([])
    setPickerVariant('')
    if (!productId) {
      setPickedProduct(null)
      return
    }
    const product = products.find(
      item => String(item.id) === productId,
    )
    if (product) setPickedProduct({ id: product.id, name: product.name })
    const result = await fetchProduct(Number(productId))
    if (
      !mounted.current
      || token !== pickerToken.current
      || result.kind !== 'ok'
    ) {
      return
    }
    setPickedProduct({
      id: result.product.id,
      name: result.product.name,
    })
    setPickerVariants(result.product.variants ?? [])
  }

  function searchProducts(event) {
    event.preventDefault()
    setAppliedProductQuery(productQuery.trim())
    setProductPage(1)
  }

  function clearProductSearch() {
    setProductQuery('')
    setAppliedProductQuery('')
    setProductPage(1)
    setProductAttempt(value => value + 1)
  }

  function addComponent() {
    const variantId = Number(pickerVariant)
    const variant = pickerVariants.find(item => item.id === variantId)
    if (!variant) {
      setAlert({ tone: 'error', text: 'Escolha uma variante para adicionar.' })
      return
    }
    if (form.items.some(item => item.variant_id === variantId)) {
      setAlert({ tone: 'error', text: 'Este componente já está no kit.' })
      return
    }
    const quantity = Number(pickerQuantity)
    if (!Number.isInteger(quantity) || quantity < 1) {
      setAlert({
        tone: 'error',
        text: 'Informe uma quantidade inteira positiva.',
      })
      return
    }
    const product = products.find(
      item => item.id === Number(pickerProduct),
    ) ?? (
      pickedProduct?.id === Number(pickerProduct) ? pickedProduct : null
    )
    setForm(current => ({
      ...current,
      items: [
        ...current.items,
        {
          variant_id: variant.id,
          sku: variant.sku,
          label: variant.label,
          product_name: product?.name ?? '',
          quantity: String(quantity),
          sort_order: current.items.length,
        },
      ],
    }))
    setDirty(true)
    setAlert(null)
    setPickerVariant('')
    setPickerQuantity('1')
  }

  function updateComponent(index, field, value) {
    setForm(current => ({
      ...current,
      items: current.items.map((item, position) => (
        position === index ? { ...item, [field]: value } : item
      )),
    }))
    setDirty(true)
  }

  function removeComponent(index) {
    setForm(current => ({
      ...current,
      items: current.items.filter((_, position) => position !== index),
    }))
    setDirty(true)
  }

  function buildPayload() {
    const errors = {}
    const title = form.title.trim()
    if (!title) errors.title = 'Informe o título.'
    const description = form.description.trim()
    const category = Number(form.category)
    if (!Number.isInteger(category) || category < 1) {
      errors.category = 'Escolha uma categoria.'
    }
    let price = null
    try {
      price = normalizePriceInput(form.price)
    } catch (error) {
      errors.price = error.message
    }
    if (price !== null && !validKitPrice(price)) {
      errors.price = 'Preço inválido.'
    }
    const startsAt = form.starts_at
      ? fromDateTimeLocal(form.starts_at)
      : null
    if (form.starts_at && startsAt === null) {
      errors.starts_at = 'Data de início inválida.'
    }
    const endsAt = form.ends_at ? fromDateTimeLocal(form.ends_at) : null
    if (form.ends_at && endsAt === null) {
      errors.ends_at = 'Data de encerramento inválida.'
    }
    if (startsAt && endsAt && new Date(endsAt) <= new Date(startsAt)) {
      errors.ends_at = 'O encerramento deve ser depois do início.'
    }
    const sortOrder = Number(form.sort_order)
    if (!Number.isInteger(sortOrder) || sortOrder < 0) {
      errors.sort_order = 'Use um inteiro não negativo.'
    }
    const items = form.items.map((item, index) => {
      const quantity = Number(item.quantity)
      if (!Number.isInteger(quantity) || quantity < 1) {
        errors.items = 'Informe quantidades inteiras positivas.'
      }
      return {
        variant: item.variant_id,
        quantity,
        sort_order: index,
      }
    })
    const payload = {
      title,
      description,
      category,
      price,
      items,
      starts_at: startsAt,
      ends_at: endsAt,
      featured: Boolean(form.featured),
      sort_order: sortOrder,
    }
    if (!kit) payload.kind = 'kit'
    if (kit) payload.expected_version = kit.version
    return { errors, payload }
  }

  function handleFailure(result) {
    if (result.kind === 'validation' || result.kind === 'invalid') {
      const fields = result.fields ?? {}
      setFieldErrors(fields)
      const text = Object.values(fields).flat().filter(Boolean).join(' ')
      setAlert({ tone: 'error', text: text || 'Dados inválidos.' })
      return
    }
    const messages = {
      listing_state_conflict: result.detail
        || 'Esta transição não é permitida no estado atual.',
      listing_not_editable: 'Somente rascunhos podem ser editados.',
      listing_version_conflict:
        'O kit mudou em outra sessão. Recarregue antes de salvar; '
        + 'seu formulário foi mantido.',
      operation_conflict:
        'Esta operação já foi usada em outra intenção. Verifique o estado '
        + 'antes de tentar de novo.',
      listing_window_ended: 'A janela deste kit já terminou.',
      not_found: 'Kit não encontrado.',
      invalid_response:
        'Resposta inválida ou incompleta. Verifique o estado antes de tentar '
        + 'novamente.',
    }
    setAlert({
      tone: 'error',
      text: messages[result.kind] ?? adminErrorMessage(result.kind),
    })
  }

  function persistPending(record) {
    if (!saveKitPending(userId, record)) {
      setAlert({
        tone: 'error',
        text:
          'Não foi possível registrar a operação pendente neste navegador. '
          + 'Nada foi enviado; o rascunho foi preservado.',
      })
      return false
    }
    setPendingRecord(record)
    onPendingChange?.(record)
    return true
  }

  function clearPersistedPending() {
    clearKitPending(userId)
    setPendingRecord(null)
    onPendingChange?.(null)
  }

  function isIndeterminate(result) {
    return ['uncertain', 'timeout', 'network', 'invalid_response'].includes(
      result.kind,
    )
  }

  async function sendDraft(operationOverride = null, savedRecord = null) {
    let record
    if (savedRecord) {
      record = savedRecord
    } else {
      const { errors, payload } = buildPayload()
      if (Object.keys(errors).length) {
        setFieldErrors(errors)
        setAlert({
          tone: 'error',
          text: 'Revise os campos destacados antes de salvar.',
        })
        return null
      }
      const operationId = operationOverride ?? newOperationId()
      record = {
        operationId,
        mode: kit ? 'update' : 'create',
        kitId: kit?.id ?? null,
        baseVersion: kit?.version ?? null,
        payload,
        form,
        listing: kit,
      }
    }
    setFieldErrors({})
    setAlert(null)
    if (!persistPending(record)) return null
    let result
    try {
      const body = {
        ...record.payload,
        operation_id: record.operationId,
      }
      result = record.mode === 'create'
        ? await createKit(body)
        : await updateKit(record.kitId, body)
    } catch {
      result = { kind: 'uncertain', status: 0 }
    }
    if (!mounted.current) return null
    if (result.kind === 'ok') {
      clearPersistedPending()
      setUncertain(null)
      setReconciled(false)
      setReceiptConfirmed(false)
      setKit(result.listing)
      setForm(formFromKit(result.listing))
      setDirty(false)
      setAlert({
        tone: 'success',
        text: record.mode === 'create'
          ? 'Rascunho de kit criado.'
          : 'Kit atualizado.',
      })
      onChanged?.()
      return result.listing
    }
    if (result.kind === 'aborted') return null
    if (isIndeterminate(result)) {
      setUncertain(record)
      setReconciled(false)
      setReceiptConfirmed(false)
    } else {
      clearPersistedPending()
      setUncertain(null)
      setReconciled(false)
    }
    handleFailure(result)
    return null
  }

  async function handleSave(operationOverride = null, savedRecord = null) {
    if (pending) return null
    setPending(true)
    try {
      return await sendDraft(operationOverride, savedRecord)
    } finally {
      if (mounted.current) setPending(false)
    }
  }

  async function sendAction(
    action, operationOverride = null, savedRecord = null, currentKit = kit,
  ) {
    const record = savedRecord ?? {
      operationId: operationOverride ?? newOperationId(),
      mode: 'action',
      action,
      kitId: currentKit.id,
      baseVersion: currentKit.version,
      form,
      listing: currentKit,
    }
    if (!persistPending(record)) return null
    let result
    try {
      result = await runKitAction(record.kitId, action, {
        operationId: record.operationId,
      })
    } catch {
      result = { kind: 'uncertain', status: 0 }
    }
    if (!mounted.current) return null
    if (result.kind === 'ok') {
      clearPersistedPending()
      setUncertain(null)
      setReconciled(false)
      setReceiptConfirmed(false)
      setKit(result.listing)
      setForm(formFromKit(result.listing))
      setDirty(false)
      setAlert({
        tone: 'success',
        text: ACTION_MESSAGES[action] ?? 'Ação concluída.',
      })
      onChanged?.()
      return result.listing
    }
    if (result.kind === 'aborted') return null
    if (isIndeterminate(result)) {
      setUncertain(record)
      setReconciled(false)
      setReceiptConfirmed(false)
    } else {
      clearPersistedPending()
      setUncertain(null)
      setReconciled(false)
    }
    handleFailure(result)
    return null
  }

  async function handleAction(action, operationOverride = null, savedRecord = null) {
    if (pending) return
    setPending(true)
    try {
      let current = kit
      if (
        action === 'publish'
        && !operationOverride
        && !savedRecord
        && (!kit || (kit.state === 'draft' && dirty))
      ) {
        const saved = await sendDraft()
        if (!saved) return
        current = saved
      }
      if (!current) return
      setKit(current)
      await sendAction(action, operationOverride, savedRecord, current)
    } finally {
      if (mounted.current) setPending(false)
    }
  }

  async function handlePhotoUpload(retry = false) {
    if (uploadBusy || pending) return
    if (!kit) {
      setUploadAlert({
        tone: 'error',
        text: 'Salve o rascunho antes de enviar a foto.',
      })
      return
    }
    const file = retry && uploadOperation
      ? imageFile ?? uploadOperation.file
      : imageFile
    if (!file) {
      setUploadAlert({
        tone: 'error',
        text: 'Selecione uma foto para o kit.',
      })
      return
    }
    const operationId = retry && uploadOperation
      ? uploadOperation.operationId
      : newOperationId()
    setUploadOperation({ operationId, file })
    setUploadBusy(true)
    setUploadAlert(null)
    let result
    try {
      result = await uploadKitImage(kit.id, file, operationId)
    } catch {
      result = { kind: 'uncertain', status: 0 }
    }
    if (!mounted.current) return
    setUploadBusy(false)
    if (result.kind === 'ok') {
      setUploadOperation(null)
      setImageFile(null)
      if (imageInput.current) imageInput.current.value = ''
      setKit(current => ({ ...current, image: result.image }))
      setUploadAlert({ tone: 'success', text: 'Foto do kit enviada.' })
      onChanged?.()
      return
    }
    if (result.kind === 'image_replaced') {
      setUploadOperation(null)
      setUploadAlert({
        tone: 'error',
        text:
          'Esta operação já foi substituída pela foto atual. '
          + 'Revise a foto antes de enviar outra.',
      })
      try {
        const refreshed = await fetchKit(kit.id)
        if (refreshed.kind === 'ok') {
          setKit(refreshed.listing)
          onChanged?.()
        }
      } catch { /* keep current preview */ }
      return
    }
    if (
      ['uncertain', 'timeout', 'network', 'invalid_response'].includes(result.kind)
    ) {
      setUploadAlert({
        tone: 'error',
        text:
          'Não foi possível confirmar o envio. A foto original e a operação '
          + 'foram preservadas; use “Tentar enviar mesma foto” para repetir '
          + 'exatamente a mesma operação.',
      })
      return
    }
    const text = result.fields
      ? Object.values(result.fields).flat().join(' ')
      : adminErrorMessage(result.kind)
    setUploadAlert({ tone: 'error', text: text || 'Não foi possível enviar a foto.' })
    if (result.kind !== 'validation') setUploadOperation(null)
  }

  async function reconcile() {
    if (!uncertain || reconciling) return
    setReconciling(true)
    setAlert(null)
    let result
    try {
      if (uncertain.mode === 'create') {
        result = await confirmKitCreate(
          uncertain.operationId, uncertain.payload,
        )
      } else if (uncertain.mode === 'update') {
        result = await confirmKitUpdate(
          uncertain.kitId, uncertain.operationId, uncertain.payload,
        )
      } else {
        result = await confirmKitAction(
          uncertain.kitId, uncertain.action, uncertain.operationId,
        )
      }
    } catch {
      result = { kind: 'network', status: 0 }
    }
    if (!mounted.current) return
    setReconciling(false)
    if (result.kind === 'ok' && result.verified === true) {
      const targetId = uncertain.kitId ?? result.operation.listing_id
      let detail
      try {
        detail = await fetchKit(targetId)
      } catch {
        detail = { kind: 'network' }
      }
      if (!mounted.current) return
      if (detail.kind === 'ok') {
        clearPersistedPending()
        setUncertain(null)
        setReconciled(false)
        setReceiptConfirmed(false)
        setKit(detail.listing)
        setForm(formFromKit(detail.listing))
        setDirty(false)
        setAlert({
          tone: 'success',
          text: 'Operação confirmada no servidor.',
        })
        onChanged?.()
        return
      }
      setReceiptConfirmed(true)
      setAlert({
        tone: 'error',
        text:
          'A intenção foi confirmada no servidor, mas o kit não pôde ser '
          + 'lido agora. A repetição segue bloqueada.',
      })
      return
    }
    if (result.kind === 'not_found') {
      setReconciled(true)
      setAlert({
        tone: 'error',
        text:
          'Ainda não encontramos um recibo confirmado para esta intenção. '
          + 'Isso não prova que a gravação falhou; você pode repetir com a '
          + 'mesma operação.',
      })
      return
    }
    if (result.kind === 'validation' || result.kind === 'invalid') {
      setAlert({
        tone: 'error',
        text: Object.values(result.fields ?? {}).flat().join(' ')
          || 'A intenção original não é válida.',
      })
      return
    }
    setAlert({
      tone: 'error',
      text:
        result.kind === 'operation_conflict'
          ? 'A operação existe com outra intenção. O resultado não foi confirmado.'
          : 'Não foi possível verificar o recibo agora. O rascunho foi mantido.',
    })
  }

  function retryUncertain() {
    if (!uncertain || !reconciled || receiptConfirmed) return
    if (uncertain.mode === 'action') {
      handleAction(uncertain.action, uncertain.operationId, uncertain)
    } else {
      handleSave(uncertain.operationId, uncertain)
    }
  }

  if (status === 'loading') {
    return <p className="account-pending" role="status">Carregando kit…</p>
  }
  if (status === 'error') {
    return (
      <AuthAlert tone="error">{adminErrorMessage(loadError)}</AuthAlert>
    )
  }

  const editable = !kit || kit.state === 'draft'
  const blocked = pending || Boolean(uncertain)
  const image = kit?.image ?? null
  const currentCategory = categories.find(
    item => String(item.id) === String(form.category),
  )
  const productOptions = pickedProduct
    && !products.some(item => item.id === pickedProduct.id)
    ? [pickedProduct, ...products]
    : products

  return (
    <div className="listing-editor kit-editor">
      {alert && <AuthAlert tone={alert.tone}>{alert.text}</AuthAlert>}
      {uploadAlert && <AuthAlert tone={uploadAlert.tone}>{uploadAlert.text}</AuthAlert>}
      {uncertain && (
        <AuthAlert tone="error">
          Há uma operação de kit não confirmada. Recupere pelo recibo vinculado
          à intenção original.
          <span className="account-actions">
            <button
              className="account-secondary"
              type="button"
              onClick={reconcile}
              disabled={reconciling}
            >
              {reconciling ? 'Verificando…' : 'Verificar estado'}
            </button>
            {reconciled && !receiptConfirmed && (
              <button
                className="account-secondary"
                type="button"
                onClick={retryUncertain}
              >
                Tentar de novo (mesma operação)
              </button>
            )}
          </span>
        </AuthAlert>
      )}

      <FormField
        id="kit-title"
        label="Título"
        value={form.title}
        onChange={event => update('title', event.target.value)}
        error={fieldText(fieldErrors.title)}
        disabled={!editable || blocked}
      />
      <FormField
        id="kit-description"
        label="Descrição"
        as="textarea"
        value={form.description}
        onChange={event => update('description', event.target.value)}
        error={fieldText(fieldErrors.description)}
        disabled={!editable || blocked}
      />
      <div className="field">
        <label htmlFor="kit-category">Categoria</label>
        <select
          id="kit-category"
          value={form.category}
          onChange={event => update('category', event.target.value)}
          disabled={!editable || blocked}
        >
          <option value="">Selecione</option>
          {categories
            .filter(category => category.effective_active)
            .map(category => (
              <option key={category.id} value={category.id}>
                {category.path || category.name}
              </option>
            ))}
        </select>
        {currentCategory && !currentCategory.effective_active && (
          <p className="field-error">Categoria indisponível.</p>
        )}
        {fieldErrors.category && (
          <p className="field-error">{fieldText(fieldErrors.category)}</p>
        )}
      </div>
      <FormField
        id="kit-price"
        label="Preço"
        value={form.price}
        onChange={event => update('price', event.target.value)}
        error={fieldText(fieldErrors.price)}
        disabled={!editable || blocked}
        placeholder="199,90"
      />
      <div className="field-row">
        <FormField
          id="kit-starts-at"
          label="Início"
          type="datetime-local"
          value={form.starts_at}
          onChange={event => update('starts_at', event.target.value)}
          error={fieldText(fieldErrors.starts_at)}
          disabled={!editable || blocked}
        />
        <FormField
          id="kit-ends-at"
          label="Encerramento"
          type="datetime-local"
          value={form.ends_at}
          onChange={event => update('ends_at', event.target.value)}
          error={fieldText(fieldErrors.ends_at)}
          disabled={!editable || blocked}
        />
      </div>
      <div className="field-row">
        <label className="field field--check">
          <input
            type="checkbox"
            checked={Boolean(form.featured)}
            onChange={event => update('featured', event.target.checked)}
            disabled={!editable || blocked}
          />
          Destaque
        </label>
        <FormField
          id="kit-sort-order"
          label="Ordem"
          type="number"
          min="0"
          value={form.sort_order}
          onChange={event => update('sort_order', event.target.value)}
          error={fieldText(fieldErrors.sort_order)}
          disabled={!editable || blocked}
        />
      </div>

      <section className="kit-editor__section" aria-labelledby="kit-photo-title">
        <h3 id="kit-photo-title">Foto própria</h3>
        <div className="kit-photo">
          {image ? (
            <img src={image.url} alt="Foto do kit" width={image.width} height={image.height} />
          ) : (
            <span>Sem foto</span>
          )}
        </div>
        <label htmlFor="kit-photo-input">Foto do kit</label>
        <input
          ref={imageInput}
          id="kit-photo-input"
          type="file"
          accept="image/png,image/jpeg,image/webp"
          onChange={event => {
            setImageFile(event.target.files?.[0] ?? null)
            setUploadAlert(null)
          }}
          disabled={uploadBusy || !editable}
        />
        <div className="account-actions">
          <button
            className="account-secondary"
            type="button"
            onClick={() => handlePhotoUpload(false)}
            disabled={uploadBusy || !imageFile || !kit || !editable}
          >
            {uploadBusy ? 'Enviando…' : 'Enviar foto'}
          </button>
          {uploadOperation && (
            <button
              className="account-secondary"
              type="button"
              onClick={() => handlePhotoUpload(true)}
              disabled={uploadBusy}
            >
              Tentar enviar mesma foto
            </button>
          )}
        </div>
      </section>

      <section className="kit-editor__section" aria-labelledby="kit-items-title">
        <h3 id="kit-items-title">Composição</h3>
        {form.items.length === 0 ? (
          <p className="field-hint">Nenhum componente adicionado.</p>
        ) : (
          <ul className="kit-editor__items">
            {form.items.map((item, index) => (
              <li key={itemKey(item)}>
                <span>
                  {item.product_name} — {item.label} ({item.sku})
                </span>
                <input
                  aria-label={`Quantidade de ${item.sku}`}
                  type="number"
                  min="1"
                  value={item.quantity}
                  onChange={event => updateComponent(index, 'quantity', event.target.value)}
                  disabled={!editable || blocked}
                />
                <button
                  className="account-secondary"
                  type="button"
                  onClick={() => removeComponent(index)}
                  disabled={!editable || blocked}
                >
                  Remover componente
                </button>
              </li>
            ))}
          </ul>
        )}
        {editable && (
          <>
            <form
              className="account-form product-search"
              role="search"
              onSubmit={searchProducts}
            >
              <FormField
                id="kit-product-search"
                label="Buscar produtos"
                type="search"
                value={productQuery}
                onChange={event => setProductQuery(event.target.value)}
                autoComplete="off"
                disabled={blocked}
              />
              <div className="account-actions">
                <button
                  className="account-secondary"
                  type="submit"
                  disabled={blocked}
                >
                  Buscar produtos
                </button>
                <button
                  className="account-secondary"
                  type="button"
                  onClick={clearProductSearch}
                  disabled={blocked}
                >
                  Limpar busca
                </button>
              </div>
            </form>
            {(productsStatus === 'loading' || productsStatus === 'refreshing') && (
              <p className="account-pending" role="status">
                Carregando produtos…
              </p>
            )}
            {productsError && (
              <>
                <AuthAlert tone="error">
                  {adminErrorMessage(productsError.kind)}
                </AuthAlert>
                <button
                  className="account-secondary"
                  type="button"
                  onClick={() => setProductAttempt(value => value + 1)}
                  disabled={blocked}
                >
                  Tentar carregar produtos novamente
                </button>
              </>
            )}
            {productsStatus === 'ready' && products.length === 0 && !productsError && (
              <p className="account-pending">Nenhum produto encontrado.</p>
            )}
            <div className="kit-editor__picker">
              <div className="field">
                <label htmlFor="kit-product">Produto</label>
                <select
                  id="kit-product"
                  value={pickerProduct}
                  onChange={event => chooseProduct(event.target.value)}
                  disabled={blocked}
                >
                  <option value="">Selecione</option>
                  {productOptions.map(product => (
                    <option key={product.id} value={product.id}>
                      {product.name}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="kit-variant">Variante</label>
                <select
                  id="kit-variant"
                  value={pickerVariant}
                  onChange={event => setPickerVariant(event.target.value)}
                  disabled={blocked || pickerVariants.length === 0}
                >
                  <option value="">Selecione</option>
                  {pickerVariants.map(variant => (
                    <option key={variant.id} value={variant.id}>
                      {variant.label} ({variant.sku})
                    </option>
                  ))}
                </select>
              </div>
              <FormField
                id="kit-item-quantity"
                label="Quantidade"
                type="number"
                min="1"
                value={pickerQuantity}
                onChange={event => setPickerQuantity(event.target.value)}
                disabled={blocked}
              />
              <button
                className="account-secondary"
                type="button"
                onClick={addComponent}
                disabled={blocked}
              >
                Adicionar componente
              </button>
            </div>
            {productsMeta.pages > 1 && (
              <div className="account-pagination">
                <button
                  className="account-secondary"
                  type="button"
                  onClick={() => setProductPage(
                    Math.max(1, productsMeta.page - 1),
                  )}
                  disabled={
                    blocked
                    || productsStatus === 'refreshing'
                    || productsMeta.page <= 1
                  }
                >
                  Anterior
                </button>
                <span>
                  Página {productsMeta.page} de {productsMeta.pages} ·{' '}
                  {productsMeta.count} produto(s)
                </span>
                <button
                  className="account-secondary"
                  type="button"
                  onClick={() => setProductPage(productsMeta.page + 1)}
                  disabled={
                    blocked
                    || productsStatus === 'refreshing'
                    || productsMeta.page >= productsMeta.pages
                  }
                >
                  Próxima
                </button>
              </div>
            )}
          </>
        )}
        {fieldErrors.items && (
          <p className="field-error">{fieldText(fieldErrors.items)}</p>
        )}
      </section>

      <div className="account-actions listing-editor__actions">
        {editable && (
          <button
            className="account-submit"
            type="button"
            onClick={() => handleSave()}
            disabled={blocked}
          >
            Salvar rascunho
          </button>
        )}
        {kit?.state === 'draft' && (
          <button
            className="account-submit"
            type="button"
            onClick={() => handleAction('publish')}
            disabled={blocked}
          >
            Publicar
          </button>
        )}
        {kit && ['scheduled', 'published'].includes(kit.state) && (
          <>
            <button
              className="account-secondary"
              type="button"
              onClick={() => handleAction('pause')}
              disabled={blocked}
            >
              Pausar
            </button>
            <button
              className="account-secondary"
              type="button"
              onClick={() => handleAction('end')}
              disabled={blocked}
            >
              Encerrar
            </button>
          </>
        )}
        {kit?.state === 'paused' && (
          <>
            <button
              className="account-secondary"
              type="button"
              onClick={() => handleAction('resume')}
              disabled={blocked}
            >
              Retomar
            </button>
            <button
              className="account-secondary"
              type="button"
              onClick={() => handleAction('end')}
              disabled={blocked}
            >
              Encerrar
            </button>
          </>
        )}
      </div>
    </div>
  )
}
