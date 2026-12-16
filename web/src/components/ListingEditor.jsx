import { useEffect, useRef, useState } from 'react'
import {
  createListing,
  deleteListing,
  fetchListing,
  fetchListingOperation,
  runListingAction,
  updateListing,
} from '../api/managementListings.js'
import {
  fetchProduct,
  fetchProducts,
  newOperationId,
} from '../api/managementProducts.js'
import { priceCents } from '../lib/cart.js'
import {
  clearPending,
  loadPending,
  savePending,
} from '../lib/listingPending.js'
import {
  fromDateTimeLocal,
  normalizeLimitInput,
  normalizePriceInput,
  previewDiscountPercent,
  toDateTimeLocal,
} from '../lib/listingForm.js'
import AuthAlert from './AuthAlert.jsx'
import FormField from './FormField.jsx'
import { adminErrorMessage, fieldText } from './managementMessages.js'

const STEPS = [
  { id: 'product', label: 'Produto' },
  { id: 'variants', label: 'Variantes' },
  { id: 'pricing', label: 'Preço e limite' },
  { id: 'options', label: 'Opções' },
  { id: 'window', label: 'Janela e destaque' },
  { id: 'preview', label: 'Prévia' },
]

export const STATE_LABELS = {
  draft: 'Rascunho',
  scheduled: 'Agendado',
  published: 'Publicado',
  paused: 'Pausado',
  ended: 'Encerrado',
}

const ACTION_MESSAGES = {
  publish: 'Anúncio publicado.',
  pause: 'Anúncio pausado.',
  resume: 'Anúncio retomado.',
  republish: 'Anúncio publicado novamente.',
  end: 'Anúncio encerrado.',
}

function emptyForm() {
  return {
    product: null,
    variants: [],
    options: [],
    starts_at: '',
    ends_at: '',
    featured: false,
    sort_order: 0,
  }
}

function formFromListing(listing) {
  return {
    product: {
      id: listing.product.id,
      name: listing.product.name,
      category: listing.product.category,
      is_active: listing.product.is_active,
    },
    variants: listing.variants.map(item => ({
      variant_id: item.variant_id,
      sku: item.sku,
      label: item.label,
      base_price: item.base_price,
      is_active: item.is_active,
      offer_price: item.offer_price ?? '',
      commercial_limit: item.commercial_limit === null
        ? ''
        : String(item.commercial_limit),
    })),
    options: listing.options.map(option => ({
      name: option.name,
      kind: option.kind,
      required: option.required,
      maxLength: option.max_length ?? 120,
      choicesText: option.choices.map(choice => choice.label).join('\n'),
    })),
    starts_at: toDateTimeLocal(listing.starts_at),
    ends_at: toDateTimeLocal(listing.ends_at),
    featured: listing.featured,
    sort_order: listing.sort_order,
  }
}

function availableFromProduct(variants) {
  return variants.map(variant => ({
    variant_id: variant.variant_id ?? variant.id,
    sku: variant.sku,
    label: variant.label,
    base_price: variant.base_price,
    is_active: variant.is_active,
  }))
}

function formatPrice(value) {
  if (value === null || value === undefined) return 'Sem preço'
  const [whole, fraction = '00'] = String(value).split('.')
  return `R$ ${whole.replace(/\B(?=(\d{3})+(?!\d))/g, '.')},${fraction}`
}

export default function ListingEditor({
  listingId = null,
  userId = null,
  initialPending = null,
  onChanged,
  onDeleted,
  onBusyChange,
  onPendingChange,
}) {
  const [restoredPending] = useState(
    () => initialPending ?? loadPending(userId),
  )
  const [status, setStatus] = useState(
    restoredPending ? 'ready' : (listingId ? 'loading' : 'ready'),
  )
  const [loadError, setLoadError] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const [listing, setListing] = useState(restoredPending?.listing ?? null)
  const [form, setForm] = useState(() => restoredPending?.form ?? emptyForm())
  const [step, setStep] = useState(
    restoredPending?.step ?? (restoredPending ? 'preview' : 'product'),
  )
  const [products, setProducts] = useState([])
  const [productsStatus, setProductsStatus] = useState('idle')
  const [productQuery, setProductQuery] = useState('')
  const [appliedQuery, setAppliedQuery] = useState('')
  const [productAttempt, setProductAttempt] = useState(0)
  const [productError, setProductError] = useState(null)
  const [available, setAvailable] = useState(
    restoredPending?.available ?? [],
  )
  const [formErrors, setFormErrors] = useState({})
  const [alert, setAlert] = useState(null)
  const [pending, setPending] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [uncertain, setUncertain] = useState(restoredPending ?? null)
  const [reconciled, setReconciled] = useState(false)
  const [receiptConfirmed, setReceiptConfirmed] = useState(false)
  const [reconciling, setReconciling] = useState(false)
  const mounted = useRef(true)
  const chooseToken = useRef(0)
  const writeToken = useRef(0)
  const skipInitialFetch = useRef(Boolean(
    restoredPending
    && (restoredPending.listingId ?? null) === (listingId ?? null),
  ))

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    onBusyChange?.(pending)
  }, [pending, onBusyChange])

  useEffect(() => {
    if (!listingId || skipInitialFetch.current) return undefined
    const controller = new AbortController()
    setStatus('loading')
    setLoadError(null)
    fetchListing(listingId, { signal: controller.signal }).then(
      async result => {
        if (controller.signal.aborted || !mounted.current) return
        if (result.kind === 'ok') {
          setListing(result.listing)
          setForm(formFromListing(result.listing))
          setAvailable(availableFromProduct(result.listing.variants))
          setStep('preview')
          setStatus('ready')
          if (result.listing.state === 'draft') {
            const detail = await fetchProduct(
              result.listing.product.id, { signal: controller.signal },
            )
            if (
              !controller.signal.aborted
              && mounted.current
              && detail.kind === 'ok'
            ) {
              setAvailable(availableFromProduct(detail.product.variants))
            }
          }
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
  }, [listingId, attempt])

  useEffect(() => {
    if (listingId || form.product || status !== 'ready') return undefined
    const controller = new AbortController()
    setProductsStatus('loading')
    fetchProducts({
      q: appliedQuery,
      pageSize: 20,
      signal: controller.signal,
    }).then(
      result => {
        if (controller.signal.aborted || !mounted.current) return
        if (result.kind === 'ok') {
          setProducts(result.products)
          setProductsStatus('ready')
          setProductError(null)
          return
        }
        if (result.kind === 'aborted') return
        setProductError(result.kind)
        setProductsStatus('error')
      },
      () => {
        if (controller.signal.aborted) return
        setProductError('network')
        setProductsStatus('error')
      },
    )
    return () => controller.abort()
  }, [listingId, form.product, appliedQuery, productAttempt, status])

  async function chooseProduct(summary) {
    if (pending) return
    const token = chooseToken.current + 1
    chooseToken.current = token
    setPending(true)
    setProductError(null)
    const result = await fetchProduct(summary.id)
    if (!mounted.current || token !== chooseToken.current) return
    setPending(false)
    if (result.kind !== 'ok') {
      setProductError(result.kind)
      return
    }
    setForm(current => ({
      ...current,
      product: {
        id: result.product.id,
        name: result.product.name,
        category: result.product.category,
        is_active: result.product.is_active,
      },
      variants: [],
    }))
    setAvailable(availableFromProduct(result.product.variants))
    setStep('variants')
  }

  function update(field, value) {
    setForm(current => ({ ...current, [field]: value }))
    setFormErrors(current => {
      if (!current[field]) return current
      const next = { ...current }
      delete next[field]
      return next
    })
  }

  function toggleVariant(source) {
    if (listing && listing.state !== 'draft') return
    setForm(current => {
      const exists = current.variants.some(
        item => item.variant_id === source.variant_id,
      )
      if (exists) {
        return {
          ...current,
          variants: current.variants.filter(
            item => item.variant_id !== source.variant_id,
          ),
        }
      }
      return {
        ...current,
        variants: [
          ...current.variants,
          {
            variant_id: source.variant_id,
            sku: source.sku,
            label: source.label,
            base_price: source.base_price,
            is_active: source.is_active,
            offer_price: '',
            commercial_limit: '',
          },
        ],
      }
    })
  }

  function updateVariant(variantId, field, value) {
    setForm(current => ({
      ...current,
      variants: current.variants.map(item => (
        item.variant_id === variantId ? { ...item, [field]: value } : item
      )),
    }))
    setFormErrors(current => {
      const key = `${field}:${variantId}`
      if (!current[key]) return current
      const next = { ...current }
      delete next[key]
      return next
    })
  }

  function addOption() {
    setForm(current => ({
      ...current,
      options: [
        ...current.options,
        {
          name: '',
          kind: 'single_choice',
          required: false,
          maxLength: 120,
          choicesText: '',
        },
      ],
    }))
  }

  function updateOption(index, field, value) {
    setForm(current => ({
      ...current,
      options: current.options.map((option, position) => (
        position === index ? { ...option, [field]: value } : option
      )),
    }))
  }

  function removeOption(index) {
    setForm(current => ({
      ...current,
      options: current.options.filter((_, position) => position !== index),
    }))
  }

  function buildPayload() {
    const errors = {}
    if (!form.product) errors.product = 'Escolha um produto.'

    const variants = form.variants.map((item, index) => {
      let offer = null
      let limit = null
      try {
        offer = normalizePriceInput(item.offer_price)
      } catch (error) {
        errors[`offer:${item.variant_id}`] = error.message
      }
      try {
        limit = normalizeLimitInput(item.commercial_limit)
      } catch (error) {
        errors[`limit:${item.variant_id}`] = error.message
      }
      if (offer !== null) {
        if (item.base_price === null) {
          errors[`offer:${item.variant_id}`] = 'Variante sem preço-base.'
        } else if (priceCents(offer) >= priceCents(item.base_price)) {
          errors[`offer:${item.variant_id}`] = (
            'A oferta deve ser menor que o preço-base.'
          )
        }
      }
      return {
        variant: item.variant_id,
        offer_price: offer,
        commercial_limit: limit,
        sort_order: index,
      }
    })

    const options = form.options.map((option, index) => {
      const name = option.name.trim()
      if (!name) errors.options = 'Informe o nome de cada opção.'
      const labels = option.kind === 'single_choice'
        ? option.choicesText.split('\n').map(line => line.trim()).filter(Boolean)
        : []
      return {
        name,
        kind: option.kind,
        required: option.required,
        max_length: option.kind === 'free_text'
          ? Number(option.maxLength) || 120
          : null,
        sort_order: index,
        choices: labels.map((label, position) => ({
          label,
          sort_order: position,
        })),
      }
    })

    const startsAt = fromDateTimeLocal(form.starts_at)
    const endsAt = fromDateTimeLocal(form.ends_at)
    if (form.starts_at && startsAt === null) {
      errors.starts_at = 'Data de início inválida.'
    }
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

    return {
      errors,
      payload: {
        ...(listing ? {} : { product: form.product?.id }),
        variants,
        options,
        starts_at: startsAt,
        ends_at: endsAt,
        featured: form.featured,
        sort_order: sortOrder,
      },
    }
  }

  function handleFailure(result) {
    if (result.kind === 'validation' || result.kind === 'invalid') {
      const fields = result.fields ?? {}
      setFormErrors(fields)
      const text = Object.values(fields).flat().filter(Boolean).join(' ')
      setAlert({ tone: 'error', text: text || 'Dados inválidos.' })
      return
    }
    const messages = {
      listing_overlap: 'Já existe uma campanha deste produto neste período.',
      listing_window_ended: 'A janela deste anúncio já terminou.',
      listing_state_conflict: result.detail
        || 'Esta transição não é permitida no estado atual.',
      listing_not_editable: 'Somente rascunhos podem ser editados.',
      listing_version_conflict:
        'O anúncio mudou em outra sessão. Recarregue antes de salvar; '
        + 'seu formulário foi mantido.',
      operation_conflict:
        'Esta operação já foi usada em outra ação. Verifique o estado antes '
        + 'de tentar de novo.',
      not_found: 'Anúncio não encontrado.',
      invalid_response:
        'Resposta da gravação inválida ou incompleta. Não é possível '
        + 'confirmar o commit; verifique o estado antes de tentar novamente.',
      uncertain: 'Não foi possível confirmar a gravação. Confira a lista antes de tentar de novo.',
    }
    setAlert({
      tone: 'error',
      text: messages[result.kind] ?? adminErrorMessage(result.kind),
    })
  }

  function persistPending(record) {
    if (!savePending(userId, record)) return false
    onPendingChange?.(record)
    return true
  }

  function clearPersistedPending() {
    clearPending(userId)
    onPendingChange?.(null)
  }

  function pendingRecord(mode, operationId, extra = {}) {
    const snapshotListing = extra.snapshotListing !== undefined
      ? extra.snapshotListing
      : listing
    const snapshotForm = extra.snapshotForm !== undefined
      ? extra.snapshotForm
      : form
    const snapshotAvailable = extra.snapshotAvailable !== undefined
      ? extra.snapshotAvailable
      : available
    const snapshotStep = extra.snapshotStep !== undefined
      ? extra.snapshotStep
      : step
    return {
      operationId,
      mode,
      action: extra.action ?? null,
      listingId: extra.listingId ?? snapshotListing?.id ?? null,
      baseVersion: extra.baseVersion ?? snapshotListing?.version ?? null,
      form: snapshotForm,
      available: snapshotAvailable,
      listing: snapshotListing,
      step: snapshotStep,
    }
  }

  const STORAGE_ERROR =
    'Não foi possível registrar a operação pendente neste navegador. '
    + 'Nada foi enviado; o rascunho foi preservado. Libere o armazenamento '
    + 'local e tente novamente.'

  function isIndeterminate(result) {
    return ['uncertain', 'timeout', 'network', 'invalid_response'].includes(
      result.kind,
    )
  }

  async function persist(operationOverride = null) {
    const { errors, payload } = buildPayload()
    if (Object.keys(errors).length) {
      setFormErrors(errors)
      setAlert({
        tone: 'error',
        text: 'Revise os campos destacados antes de salvar.',
      })
      return null
    }
    setFormErrors({})
    setAlert(null)
    const token = writeToken.current + 1
    writeToken.current = token
    const operationId = operationOverride ?? newOperationId()
    const savingExisting = Boolean(listing)
    const record = pendingRecord(
      savingExisting ? 'update' : 'create',
      operationId,
    )
    // Persist and verify read-back before sending: navigation or reload
    // during the request must keep the same key and snapshot; otherwise fail
    // closed without sending anything.
    if (!persistPending(record)) {
      setAlert({ tone: 'error', text: STORAGE_ERROR })
      return null
    }
    const writePayload = savingExisting
      ? {
        ...payload,
        expected_version: listing.version,
        operation_id: operationId,
      }
      : { ...payload, operation_id: operationId }
    let result
    try {
      result = savingExisting
        ? await updateListing(listing.id, writePayload)
        : await createListing(writePayload)
    } catch {
      result = { kind: 'uncertain', status: 0 }
    }
    if (!mounted.current || token !== writeToken.current) return null
    if (result.kind === 'ok') {
      clearPersistedPending()
      setUncertain(null)
      setReconciled(false)
      setReceiptConfirmed(false)
      setListing(result.listing)
      setForm(formFromListing(result.listing))
      setAlert({
        tone: 'success',
        text: listing ? 'Anúncio atualizado.' : 'Rascunho criado.',
      })
      onChanged?.()
      return result.listing
    }
    if (result.kind === 'aborted') return null
    if (isIndeterminate(result)) {
      persistPending(record)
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

  async function handleSave(operationOverride = null) {
    if (pending) return
    const override = typeof operationOverride === 'string'
      ? operationOverride
      : null
    setPending(true)
    try {
      await persist(override)
    } finally {
      if (mounted.current) setPending(false)
    }
  }

  async function handleAction(action, operationOverride = null) {
    if (pending) return
    setPending(true)
    try {
      let current = listing
      if (
        !operationOverride
        && action === 'publish'
        && (!current || current.state === 'draft')
      ) {
        const saved = await persist()
        if (!saved) return
        current = saved
      }
      if (!current) return
      const token = writeToken.current + 1
      writeToken.current = token
      const operationId = operationOverride ?? newOperationId()
      const snapshotListing = current
      const snapshotForm = formFromListing(current)
      const snapshotAvailable = available.length
        ? available
        : availableFromProduct(current.variants ?? [])
      const record = pendingRecord('action', operationId, {
        action,
        listingId: current.id,
        baseVersion: current.version,
        snapshotListing,
        snapshotForm,
        snapshotAvailable,
      })
      if (!persistPending(record)) {
        setAlert({ tone: 'error', text: STORAGE_ERROR })
        return
      }
      let result
      try {
        result = await runListingAction(current.id, action, { operationId })
      } catch {
        result = { kind: 'uncertain', status: 0 }
      }
      if (!mounted.current || token !== writeToken.current) return
      if (result.kind === 'ok') {
        clearPersistedPending()
        setUncertain(null)
        setReconciled(false)
        setReceiptConfirmed(false)
        setListing(result.listing)
        setForm(formFromListing(result.listing))
        setFormErrors({})
        setAlert({ tone: 'success', text: ACTION_MESSAGES[action] })
        onChanged?.()
        return
      }
      if (result.kind === 'aborted') return
      if (isIndeterminate(result)) {
        persistPending(record)
        setUncertain(record)
        setReconciled(false)
        setReceiptConfirmed(false)
      } else {
        clearPersistedPending()
        setUncertain(null)
        setReconciled(false)
      }
      handleFailure(result)
    } finally {
      if (mounted.current) setPending(false)
    }
  }

  async function handleDelete() {
    if (pending || !listing) return
    setPending(true)
    setAlert(null)
    let result
    try {
      result = await deleteListing(listing.id)
    } catch {
      result = { kind: 'uncertain', status: 0 }
    }
    if (!mounted.current) return
    if (result.kind === 'ok' || result.kind === 'not_found') {
      setPending(false)
      setConfirmDelete(false)
      onDeleted?.(listing.id)
      return
    }
    if (isIndeterminate(result)) {
      let check
      try {
        check = await fetchListing(listing.id)
      } catch {
        check = { kind: 'network' }
      }
      if (!mounted.current) return
      setPending(false)
      if (check.kind === 'not_found') {
        setConfirmDelete(false)
        onDeleted?.(listing.id)
        return
      }
      if (check.kind === 'ok') {
        setAlert({
          tone: 'error',
          text: 'Não foi possível excluir o anúncio. Ele continua cadastrado.',
        })
        return
      }
      setAlert({
        tone: 'error',
        text:
          'Não foi possível confirmar a exclusão. Atualize a lista antes de '
          + 'tentar novamente.',
      })
      return
    }
    setPending(false)
    handleFailure(result)
  }

  function receiptMatches(uncertainState, operation) {
    if (uncertainState.mode === 'create') {
      return operation.kind === 'create'
    }
    if (uncertainState.mode === 'update') {
      return (
        operation.action === 'update'
        && operation.listing_id === uncertainState.listingId
      )
    }
    return (
      operation.action === uncertainState.action
      && operation.listing_id === uncertainState.listingId
    )
  }

  async function reconcile() {
    if (!uncertain || reconciling) return
    setReconciling(true)
    let result
    try {
      result = await fetchListingOperation(uncertain.operationId)
    } catch {
      result = { kind: 'network' }
    }
    if (!mounted.current) return
    if (result.kind === 'ok') {
      if (!receiptMatches(uncertain, result.operation)) {
        setReconciling(false)
        setReceiptConfirmed(false)
        setReconciled(false)
        setAlert({
          tone: 'error',
          text:
            'O recibo encontrado não corresponde a esta operação. '
            + 'A nova tentativa segue bloqueada.',
        })
        return
      }
      let detail
      try {
        detail = await fetchListing(result.operation.listing_id)
      } catch {
        detail = { kind: 'network' }
      }
      if (!mounted.current) return
      setReconciling(false)
      if (detail.kind === 'ok') {
        clearPersistedPending()
        setUncertain(null)
        setReconciled(false)
        setReceiptConfirmed(false)
        setListing(detail.listing)
        setForm(formFromListing(detail.listing))
        setAlert({
          tone: 'success',
          text: 'Operação confirmada no servidor.',
        })
        onChanged?.()
        return
      }
      setReceiptConfirmed(true)
      setReconciled(false)
      setAlert({
        tone: 'error',
        text:
          'A operação foi confirmada no servidor, mas não foi possível ler '
          + 'o anúncio agora. A repetição segue bloqueada; verifique '
          + 'novamente.',
      })
      return
    }
    setReconciling(false)
    if (result.kind === 'not_found') {
      setReceiptConfirmed(false)
      setReconciled(true)
      setAlert({
        tone: 'error',
        text:
          'Ainda não encontramos o recibo desta operação. Isso não prova que '
          + 'a gravação falhou; você pode repetir com a mesma operação.',
      })
      return
    }
    setReceiptConfirmed(false)
    setReconciled(false)
    setAlert({
      tone: 'error',
      text:
        'Não foi possível verificar o estado agora. O rascunho foi mantido e '
        + 'a repetição segue bloqueada até uma leitura bem-sucedida.',
    })
  }

  function retryUncertain() {
    if (!uncertain || !reconciled || receiptConfirmed) return
    const target = uncertain
    setReconciled(false)
    if (target.mode === 'action') {
      handleAction(target.action, target.operationId)
    } else {
      handleSave(target.operationId)
    }
  }

  function resetProduct() {
    if (listing) return
    setForm(current => ({ ...current, product: null, variants: [] }))
    setAvailable([])
    setStep('product')
  }

  const editable = !listing || listing.state === 'draft'
  const locked = pending || Boolean(uncertain)

  if (status === 'loading') {
    return <p className="account-pending" role="status">Carregando anúncio…</p>
  }

  if (status === 'error') {
    return (
      <>
        <AuthAlert tone="error">{adminErrorMessage(loadError)}</AuthAlert>
        <button
          className="account-secondary"
          type="button"
          onClick={() => setAttempt(value => value + 1)}
        >
          Tentar de novo
        </button>
      </>
    )
  }

  return (
    <div className="listing-editor">
      {alert && <AuthAlert tone={alert.tone}>{alert.text}</AuthAlert>}

      {listing && (
        <p className="listing-editor__state">
          Situação: <strong>{STATE_LABELS[listing.state]}</strong>
          {listing.published_at ? ' · já publicado' : ''}
          {listing.ends_at ? '' : ' · sem encerramento definido'}
        </p>
      )}

      <div className="listing-steps" role="tablist" aria-label="Etapas do anúncio">
        {STEPS.map(item => (
          <button
            key={item.id}
            type="button"
            role="tab"
            aria-selected={step === item.id}
            onClick={() => setStep(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>

      {step === 'product' && (
        <section className="listing-step" aria-label="Produto">
          {form.product ? (
            <>
              <h3>{form.product.name}</h3>
              <p className="field-hint">
                {form.product.category?.path
                  || form.product.category?.name
                  || 'Categoria indisponível'}
                {form.product.is_active ? '' : ' · produto inativo'}
              </p>
              {!listing && (
                <button
                  className="account-secondary"
                  type="button"
                  onClick={resetProduct}
                  disabled={pending}
                >
                  Trocar produto
                </button>
              )}
            </>
          ) : (
            <>
              <form
                className="account-form product-search"
                role="search"
                onSubmit={event => {
                  event.preventDefault()
                  setAppliedQuery(productQuery.trim())
                }}
              >
                <FormField
                  id="listing-product-search"
                  label="Buscar produto"
                  type="search"
                  value={productQuery}
                  onChange={event => setProductQuery(event.target.value)}
                  autoComplete="off"
                />
                <div className="account-actions">
                  <button className="account-secondary" type="submit">
                    Buscar
                  </button>
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => {
                      setProductQuery('')
                      setAppliedQuery('')
                      setProductAttempt(value => value + 1)
                    }}
                  >
                    Limpar
                  </button>
                </div>
              </form>
              {productsStatus === 'loading' && (
                <p className="account-pending" role="status">Carregando produtos…</p>
              )}
              {productsStatus === 'error' && (
                <AuthAlert tone="error">{adminErrorMessage(productError)}</AuthAlert>
              )}
              {productsStatus === 'ready' && products.length === 0 && (
                <p className="account-pending">Nenhum produto encontrado.</p>
              )}
              {products.length > 0 && (
                <ul className="listing-product-list">
                  {products.map(product => (
                    <li key={product.id}>
                      <div>
                        <strong>{product.name}</strong>
                        <span>
                          {product.category?.path || product.category?.name}
                        </span>
                      </div>
                      <button
                        className="account-secondary"
                        type="button"
                        onClick={() => chooseProduct(product)}
                        disabled={pending}
                      >
                        Selecionar
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {productError && productsStatus !== 'error' && (
                <AuthAlert tone="error">{adminErrorMessage(productError)}</AuthAlert>
              )}
            </>
          )}
          {formErrors.product && (
            <p className="field-error">{formErrors.product}</p>
          )}
        </section>
      )}

      {step === 'variants' && (
        <section className="listing-step" aria-label="Variantes">
          {!form.product ? (
            <p className="account-pending">Escolha um produto primeiro.</p>
          ) : available.length === 0 ? (
            <p className="account-pending">
              Este produto não tem variantes cadastradas.
            </p>
          ) : (
            <ul className="listing-variant-select">
              {available.map(item => {
                const checked = form.variants.some(
                  entry => entry.variant_id === item.variant_id,
                )
                return (
                  <li key={item.variant_id}>
                    <label className="field field--check">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleVariant(item)}
                        disabled={!editable || locked}
                      />
                      <span>
                        <strong>{item.sku}</strong> · {item.label} ·{' '}
                        {formatPrice(item.base_price)}
                        {item.is_active ? '' : ' · variante inativa'}
                      </span>
                    </label>
                  </li>
                )
              })}
            </ul>
          )}
          <p className="field-hint">
            {form.variants.length} variante(s) selecionada(s). Uma variante
            esgotada continua no anúncio como indisponível.
          </p>
          {formErrors.variants && (
            <p className="field-error">{fieldText(formErrors.variants)}</p>
          )}
        </section>
      )}

      {step === 'pricing' && (
        <section className="listing-step" aria-label="Preço e limite">
          {form.variants.length === 0 ? (
            <p className="account-pending">
              Selecione ao menos uma variante para configurar preço de oferta
              e limite comercial.
            </p>
          ) : (
            form.variants.map(item => (
              <fieldset key={item.variant_id} className="listing-pricing">
                <legend>
                  {item.sku} · {item.label} · base {formatPrice(item.base_price)}
                </legend>
                <FormField
                  id={`listing-offer-${item.variant_id}`}
                  label={`Preço de oferta (${item.sku})`}
                  value={item.offer_price}
                  onChange={event => updateVariant(
                    item.variant_id, 'offer_price', event.target.value,
                  )}
                  placeholder="Ex.: 299,90"
                  error={formErrors[`offer:${item.variant_id}`]}
                  disabled={!editable || locked}
                  autoComplete="off"
                />
                <FormField
                  id={`listing-limit-${item.variant_id}`}
                  label={`Limite comercial de unidades (${item.sku})`}
                  value={item.commercial_limit}
                  onChange={event => updateVariant(
                    item.variant_id, 'commercial_limit', event.target.value,
                  )}
                  placeholder="Vazio = ilimitado"
                  error={formErrors[`limit:${item.variant_id}`]}
                  disabled={!editable || locked}
                  inputMode="numeric"
                />
              </fieldset>
            ))
          )}
          <p className="field-hint">
            A oferta não altera o preço-base e deve ser menor que ele. O limite
            comercial é independente do estoque físico.
          </p>
        </section>
      )}

      {step === 'options' && (
        <section className="listing-step" aria-label="Opções">
          {form.options.length === 0 && (
            <p className="account-pending">
              Nenhuma opção informativa. Opções não alteram o preço.
            </p>
          )}
          {form.options.map((option, index) => (
            <fieldset key={index} className="listing-option">
              <legend>Opção {index + 1}</legend>
              <FormField
                id={`listing-option-name-${index}`}
                label="Nome"
                value={option.name}
                onChange={event => updateOption(index, 'name', event.target.value)}
                disabled={!editable || locked}
                maxLength="80"
              />
              <FormField
                id={`listing-option-kind-${index}`}
                label="Tipo"
                as="select"
                value={option.kind}
                onChange={event => updateOption(index, 'kind', event.target.value)}
                disabled={!editable || locked}
              >
                <option value="single_choice">Escolha única</option>
                <option value="free_text">Texto livre</option>
              </FormField>
              <label className="field field--check">
                <input
                  type="checkbox"
                  checked={option.required}
                  onChange={event => updateOption(index, 'required', event.target.checked)}
                  disabled={!editable || locked}
                />
                Obrigatória
              </label>
              {option.kind === 'single_choice' ? (
                <FormField
                  id={`listing-option-choices-${index}`}
                  label="Alternativas"
                  as="textarea"
                  rows="3"
                  hint="Uma alternativa por linha."
                  value={option.choicesText}
                  onChange={event => updateOption(index, 'choicesText', event.target.value)}
                  disabled={!editable || locked}
                />
              ) : (
                <FormField
                  id={`listing-option-max-${index}`}
                  label="Limite de texto da resposta"
                  type="number"
                  min="1"
                  max="500"
                  value={option.maxLength}
                  onChange={event => updateOption(index, 'maxLength', event.target.value)}
                  disabled={!editable || locked}
                />
              )}
              <button
                className="account-secondary"
                type="button"
                onClick={() => removeOption(index)}
                disabled={!editable || locked}
              >
                Remover opção
              </button>
            </fieldset>
          ))}
          {formErrors.options && (
            <p className="field-error">{fieldText(formErrors.options)}</p>
          )}
          <button
            className="account-secondary"
            type="button"
            onClick={addOption}
            disabled={!editable || locked}
          >
            Adicionar opção
          </button>
        </section>
      )}

      {step === 'window' && (
        <section className="listing-step" aria-label="Janela e destaque">
          <FormField
            id="listing-starts-at"
            label="Início"
            type="datetime-local"
            value={form.starts_at}
            onChange={event => update('starts_at', event.target.value)}
            error={formErrors.starts_at}
            disabled={!editable || locked}
            hint="Vazio publica imediatamente. Data futura agenda o anúncio."
          />
          <FormField
            id="listing-ends-at"
            label="Encerramento"
            type="datetime-local"
            value={form.ends_at}
            onChange={event => update('ends_at', event.target.value)}
            error={formErrors.ends_at}
            disabled={!editable || locked}
            hint="Vazio deixa a campanha sem encerramento."
          />
          <label className="field field--check">
            <input
              type="checkbox"
              checked={form.featured}
              onChange={event => update('featured', event.target.checked)}
              disabled={!editable || locked}
            />
            Destacar na seção de destaques da home
          </label>
          <FormField
            id="listing-sort-order"
            label="Ordem entre destaques"
            type="number"
            min="0"
            value={form.sort_order}
            onChange={event => update('sort_order', event.target.value)}
            error={formErrors.sort_order}
            disabled={!editable || locked}
            hint="Afeta apenas a seção de destaques."
          />
        </section>
      )}

      {step === 'preview' && (
        <section className="listing-step listing-preview" aria-label="Prévia">
          <h3>{form.product?.name || 'Produto não escolhido'}</h3>
          <p className="field-hint">
            {form.product?.category?.path || form.product?.category?.name || ''}
          </p>
          {form.variants.length === 0 ? (
            <p className="account-pending">Nenhuma variante selecionada.</p>
          ) : (
            <ul>
              {form.variants.map(item => {
                let offer = null
                try {
                  offer = normalizePriceInput(item.offer_price)
                } catch {
                  offer = null
                }
                const percent = offer && item.base_price
                  ? previewDiscountPercent(item.base_price, offer)
                  : null
                return (
                  <li key={item.variant_id}>
                    <strong>{item.label}</strong>{' '}
                    {item.base_price ? formatPrice(item.base_price) : 'Sem preço'}
                    {offer && (
                      <>
                        {' → '}{formatPrice(offer)}
                        {percent && ` (-${percent}%)`}
                      </>
                    )}
                    {item.commercial_limit && (
                      ` · limite ${item.commercial_limit}`
                    )}
                  </li>
                )
              })}
            </ul>
          )}
          {form.options.length > 0 && (
            <p>
              Opções: {form.options.map(option => option.name || 'sem nome').join(', ')}
            </p>
          )}
          <p>
            Janela: {form.starts_at || 'agora'} → {form.ends_at || 'sem encerramento'}
            {form.featured ? ' · destaque' : ''}
          </p>
          <p className="field-hint">
            Prévia local. O servidor recalcula preços, percentual e
            disponibilidade ao salvar.
          </p>
        </section>
      )}

      {!(confirmDelete && listing?.state === 'ended' && !uncertain) && (
      <div className="account-actions listing-editor__actions">
        {uncertain ? (
          <>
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
                className="account-submit"
                type="button"
                onClick={retryUncertain}
              >
                Tentar de novo (mesma operação)
              </button>
            )}
          </>
        ) : (
          <>
            {editable && (
              <>
                <button
                  className="account-secondary"
                  type="button"
                  onClick={() => handleSave()}
                  disabled={pending}
                >
                  {pending ? 'Salvando…' : 'Salvar rascunho'}
                </button>
                <button
                  className="account-submit"
                  type="button"
                  onClick={() => handleAction('publish')}
                  disabled={pending}
                >
                  Publicar
                </button>
              </>
            )}
            {listing && ['scheduled', 'published'].includes(listing.state) && (
              <>
                <button
                  className="account-secondary"
                  type="button"
                  onClick={() => handleAction('pause')}
                  disabled={pending}
                >
                  Pausar
                </button>
                <button
                  className="account-secondary"
                  type="button"
                  onClick={() => handleAction('end')}
                  disabled={pending}
                >
                  Encerrar
                </button>
              </>
            )}
            {listing?.state === 'paused' && (
              <>
                <button
                  className="account-submit"
                  type="button"
                  onClick={() => handleAction('resume')}
                  disabled={pending}
                >
                  Retomar
                </button>
                <button
                  className="account-secondary"
                  type="button"
                  onClick={() => handleAction('end')}
                  disabled={pending}
                >
                  Encerrar
                </button>
              </>
            )}
            {listing?.state === 'ended' && (
              <>
                <button
                  className="account-submit"
                  type="button"
                  onClick={() => handleAction('republish')}
                  disabled={pending}
                >
                  Publicar novamente
                </button>
                <button
                  className="account-secondary listing-delete-button"
                  type="button"
                  onClick={() => setConfirmDelete(true)}
                  disabled={pending}
                >
                  Excluir
                </button>
              </>
            )}
          </>
        )}
      </div>
      )}
      {confirmDelete && listing?.state === 'ended' && !uncertain && (
        <div
          className="listing-confirm"
          role="group"
          aria-label="Confirmar exclusão do anúncio"
        >
          <p>
            Excluir “{listing.product.name}”? Esta ação não pode ser desfeita.
          </p>
          <div className="account-actions">
            <button
              className="account-secondary"
              type="button"
              onClick={() => setConfirmDelete(false)}
              disabled={pending}
            >
              Cancelar
            </button>
            <button
              className="account-submit listing-danger"
              type="button"
              onClick={handleDelete}
              disabled={pending}
            >
              {pending ? 'Excluindo…' : 'Confirmar exclusão'}
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
