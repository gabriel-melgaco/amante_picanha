import { useEffect, useMemo, useRef, useState } from 'react'
import { useAuth } from '../auth/useAuth.js'
import { fetchManagedCategories } from '../api/categories.js'
import {
  addProductImage,
  createProduct,
  fetchProduct,
  fetchProducts,
  newOperationId,
  removeProductImage,
  setProductImageCover,
  updateProduct,
  uploadProductImage,
} from '../api/managementProducts.js'
import AuthAlert from '../components/AuthAlert.jsx'
import FormField from '../components/FormField.jsx'
import ProductEditorModal from '../components/ProductEditorModal.jsx'
import ImageGalleryField from '../components/ImageGalleryField.jsx'
import ProductImageField from '../components/ProductImageField.jsx'
import ProductVariants from '../components/ProductVariants.jsx'
import { adminErrorMessage, fieldText } from '../components/managementMessages.js'
import { imageRecoveryKey } from '../lib/adminRecovery.js'

const PAGE_SIZE = 20

function ProductThumb({ image }) {
  const [state, setState] = useState('loading')
  if (!image || state === 'error') {
    return (
      <div className="product-thumb">
        <span className="product-thumb__empty">Sem foto</span>
      </div>
    )
  }
  return (
    <div className="product-thumb">
      {state === 'loading' && (
        <span className="product-thumb__loading" aria-hidden="true" />
      )}
      <img
        src={image.url}
        alt=""
        onLoad={() => setState('ready')}
        onError={() => setState('error')}
      />
    </div>
  )
}

export default function ManagementProducts() {
  const { refresh, user } = useAuth()
  const [categories, setCategories] = useState([])
  const [categoriesStatus, setCategoriesStatus] = useState('loading')
  const [categoriesError, setCategoriesError] = useState(null)
  const [categoriesAttempt, setCategoriesAttempt] = useState(0)
  const [products, setProducts] = useState([])
  const [list, setList] = useState({ count: 0, page: 1, pages: 0 })
  const [query, setQuery] = useState('')
  const [filterCategory, setFilterCategory] = useState('')
  const [filterActive, setFilterActive] = useState('')
  const [ordering, setOrdering] = useState('name')
  const [filters, setFilters] = useState({
    q: '',
    category: '',
    isActive: '',
    ordering: 'name',
  })
  const [page, setPage] = useState(1)
  const [selectedIds, setSelectedIds] = useState(() => new Set())
  const [bulkPending, setBulkPending] = useState(false)
  const [duplicating, setDuplicating] = useState(false)
  const [status, setStatus] = useState('loading')
  const [loadError, setLoadError] = useState(null)
  const [refreshing, setRefreshing] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [alert, setAlert] = useState(null)
  const [form, setForm] = useState(null)
  const [formErrors, setFormErrors] = useState({})
  const [modalTab, setModalTab] = useState('product')
  const [pending, setPending] = useState(false)
  const [galleryPending, setGalleryPending] = useState([])
  const [galleryBusy, setGalleryBusy] = useState(false)
  const [selectedId, setSelectedId] = useState(null)
  const [selected, setSelected] = useState(null)
  const [selectedStatus, setSelectedStatus] = useState('idle')
  const [selectedError, setSelectedError] = useState(null)
  const request = useRef(null)
  const detailRequest = useRef(null)
  const selectedIdRef = useRef(null)
  const imageEpoch = useRef(0)
  const formRef = useRef(null)
  const formToken = useRef(0)
  const focusErrors = useRef(false)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      request.current?.abort()
      detailRequest.current?.abort()
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    setCategoriesStatus('loading')
    fetchManagedCategories({ signal: controller.signal }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        if (result.kind === 'ok') {
          setCategories(result.categories)
          setCategoriesStatus('ready')
          setCategoriesError(null)
          return
        }
        if (result.kind === 'aborted') return
        setCategoriesError(result)
        setCategoriesStatus('error')
        if (result.kind === 'anonymous') refresh({ quiet: true })
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setCategoriesError({ kind: 'network' })
        setCategoriesStatus('error')
      },
    )
    return () => controller.abort()
  }, [categoriesAttempt, refresh])

  useEffect(() => {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setRefreshing(true)
    fetchProducts({
      q: filters.q,
      category: filters.category,
      isActive: filters.isActive,
      ordering: filters.ordering,
      page,
      pageSize: PAGE_SIZE,
      signal: controller.signal,
    }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        setRefreshing(false)
        if (result.kind === 'ok') {
          setProducts(result.products)
          setList({ count: result.count, page: result.page, pages: result.pages })
          setStatus('ready')
          setLoadError(null)
          return
        }
        if (result.kind === 'aborted') return
        setLoadError(result)
        setStatus(current => (current === 'ready' ? 'ready' : 'error'))
        if (result.kind === 'anonymous') refresh({ quiet: true })
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setRefreshing(false)
        setLoadError({ kind: 'network' })
        setStatus(current => (current === 'ready' ? 'ready' : 'error'))
      },
    )
    return () => controller.abort()
  }, [filters, page, attempt, refresh])

  useEffect(() => {
    if (!selectedId) return undefined
    detailRequest.current?.abort()
    const controller = new AbortController()
    detailRequest.current = controller
    setSelectedStatus(current => (current === 'ready' ? 'ready' : 'loading'))
    fetchProduct(selectedId, { signal: controller.signal }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        if (result.kind === 'ok') {
          setSelected(result.product)
          setSelectedStatus('ready')
          setSelectedError(null)
          return
        }
        if (result.kind === 'aborted') return
        setSelectedError(result)
        setSelectedStatus(current => (current === 'ready' ? 'ready' : 'error'))
        if (result.kind === 'anonymous') refresh({ quiet: true })
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setSelectedError({ kind: 'network' })
        setSelectedStatus('error')
      },
    )
    return () => controller.abort()
  }, [selectedId, refresh])

  useEffect(() => {
    if (!focusErrors.current || !Object.keys(formErrors).length) return
    focusErrors.current = false
    formRef.current?.querySelector('[aria-invalid="true"]')?.focus()
  }, [formErrors])

  const categoryOptions = useMemo(() => {
    const current = form?.category_id === '' || form?.category_id === undefined
      ? null
      : String(form.category_id)
    return categories.filter(category => (
      category.effective_active || String(category.id) === current
    ))
  }, [categories, form?.category_id])

  const hasCurrentCategory = categoryOptions.some(
    category => String(category.id) === String(form?.category_id),
  )

  function reload() {
    setAttempt(value => value + 1)
  }

  async function refreshSelectedNow() {
    const requestedId = selectedIdRef.current
    if (!requestedId) return { kind: 'idle', status: 0 }
    detailRequest.current?.abort()
    const controller = new AbortController()
    detailRequest.current = controller
    let result
    try {
      result = await fetchProduct(requestedId, { signal: controller.signal })
    } catch {
      result = { kind: 'network', status: 0 }
    }
    if (
      !mounted.current
      || controller.signal.aborted
      || selectedIdRef.current !== requestedId
    ) {
      return { kind: 'aborted', status: 0 }
    }
    if (result.kind === 'ok') {
      setSelected(result.product)
      setSelectedStatus('ready')
      setSelectedError(null)
      return { kind: 'ok', product: result.product }
    }
    setSelectedError(result)
    setSelectedStatus(current => (current === 'ready' ? 'ready' : 'error'))
    if (result.kind === 'anonymous') refresh({ quiet: true })
    return result
  }

  function reloadSelected() {
    return refreshSelectedNow()
  }

  function handleChanged() {
    reload()
    return refreshSelectedNow()
  }

  function openProductModal(product, tab = 'product') {
    if (pending) return
    formToken.current += 1
    focusErrors.current = false
    setForm({
      token: formToken.current,
      id: product.id,
      name: product.name,
      description: product.description,
      category_id: product.category.id === null ? '' : String(product.category.id),
      is_active: product.is_active,
    })
    setFormErrors({})
    setAlert(null)
    setGalleryPending([])
    setModalTab(tab)
    if (selectedIdRef.current === product.id) {
      refreshSelectedNow()
      return
    }
    imageEpoch.current += 1
    selectedIdRef.current = product.id
    setSelectedId(product.id)
    setSelected(null)
    setSelectedStatus('loading')
    setSelectedError(null)
  }

  function startCreate() {
    if (pending) return
    formToken.current += 1
    focusErrors.current = false
    setForm({
      token: formToken.current,
      id: null,
      name: '',
      description: '',
      category_id: '',
      is_active: true,
    })
    setFormErrors({})
    setAlert(null)
    setGalleryPending([])
    setModalTab('product')
    imageEpoch.current += 1
    selectedIdRef.current = null
    setSelectedId(null)
    setSelected(null)
    setSelectedStatus('idle')
    setSelectedError(null)
  }

  function closeForm() {
    if (pending || galleryBusy) return
    formToken.current = 0
    focusErrors.current = false
    setForm(null)
    setFormErrors({})
    setGalleryPending([])
    setModalTab('product')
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
    if (!form || pending || galleryBusy) return

    const errors = {}
    if (!form.name.trim()) errors.name = 'Informe o nome do produto.'
    if (!form.category_id) errors.category = 'Escolha uma categoria.'
    if (Object.keys(errors).length) {
      focusErrors.current = true
      setFormErrors(errors)
      return
    }

    const payload = {
      name: form.name.trim(),
      description: form.description.trim(),
      category: Number(form.category_id),
      is_active: form.is_active,
    }
    const token = form.token
    setPending(true)
    setFormErrors({})
    setAlert(null)
    let result
    try {
      result = form.id
        ? await updateProduct(form.id, payload)
        : await createProduct(payload)
    } catch {
      result = { kind: 'uncertain', status: 0 }
    }
    if (!mounted.current || token !== formToken.current) return
    setPending(false)

    if (result.kind === 'ok') {
      const created = result.product
      const pendingPhotos = galleryPending
      const wasEdit = Boolean(form.id)
      if (pendingPhotos.length > 0) {
        setForm(current => (current ? { ...current, id: created.id } : current))
        setFormErrors({})
        setModalTab('product')
        imageEpoch.current += 1
        selectedIdRef.current = created.id
        setSelected(created)
        setSelectedId(created.id)
        setSelectedStatus('ready')
        setSelectedError(null)
        const uploaded = await uploadGalleryPending(
          created.id, pendingPhotos, { successText: null },
        )
        if (!mounted.current) return
        if (uploaded) {
          formToken.current = 0
          setForm(null)
          setFormErrors({})
          setGalleryPending([])
          setModalTab('product')
          setAlert({
            tone: 'success',
            text: wasEdit ? 'Produto atualizado.' : 'Produto criado.',
          })
          reload()
        } else {
          reload()
        }
        return
      }
      formToken.current = 0
      setForm(null)
      setFormErrors({})
      setModalTab('product')
      imageEpoch.current += 1
      selectedIdRef.current = created.id
      setSelected(created)
      setSelectedId(created.id)
      setSelectedStatus('ready')
      setSelectedError(null)
      setAlert({
        tone: 'success',
        text: wasEdit ? 'Produto atualizado.' : 'Produto criado.',
      })
      reload()
      return
    }
    if (result.kind === 'aborted') return
    if (result.kind === 'validation') {
      focusErrors.current = true
      setFormErrors(result.fields ?? {})
      return
    }
    if (result.kind === 'uncertain' || result.kind === 'network'
      || result.kind === 'timeout') {
      reload()
      setAlert({
        tone: 'error',
        text:
          'Não foi possível confirmar o produto. Ele pode ter sido salvo. '
          + 'Confira a lista antes de tentar de novo.',
      })
      return
    }
    setAlert({ tone: 'error', text: adminErrorMessage(result.kind) })
  }

  function search(event) {
    event.preventDefault()
    setFilters({
      q: query.trim(),
      category: filterCategory,
      isActive: filterActive,
      ordering,
    })
    setPage(1)
    setSelectedIds(new Set())
  }

  function clearSearch() {
    setQuery('')
    setFilterCategory('')
    setFilterActive('')
    setOrdering('name')
    setFilters({ q: '', category: '', isActive: '', ordering: 'name' })
    setPage(1)
    setSelectedIds(new Set())
  }

  function changePage(next) {
    setSelectedIds(new Set())
    setPage(next)
  }

  function toggleSelected(id) {
    setSelectedIds(current => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const allOnPageSelected = (
    products.length > 0 && products.every(item => selectedIds.has(item.id))
  )

  function toggleAllOnPage() {
    setSelectedIds(current => {
      const next = new Set(current)
      if (allOnPageSelected) {
        products.forEach(item => next.delete(item.id))
      } else {
        products.forEach(item => next.add(item.id))
      }
      return next
    })
  }

  function copyPayload(item) {
    const suffix = ' (cópia)'
    const base = item.name.trim().slice(0, 120 - suffix.length).trimEnd()
    return {
      name: `${base || 'Produto'}${suffix}`,
      description: item.description,
      category: item.category.id,
      is_active: item.is_active,
    }
  }

  async function duplicateOne(item) {
    if (duplicating || bulkPending || pending || form) return
    if (item.category?.id == null) {
      setAlert({
        tone: 'error',
        text: 'Não foi possível duplicar: categoria indisponível.',
      })
      return
    }
    setDuplicating(true)
    let result
    try {
      result = await createProduct(copyPayload(item))
    } catch {
      result = { kind: 'uncertain', status: 0 }
    }
    if (!mounted.current) return
    setDuplicating(false)
    reload()
    if (result.kind === 'ok') {
      setAlert({
        tone: 'success',
        text: `Cópia criada: ${result.product.name}.`,
      })
      return
    }
    setAlert({
      tone: 'error',
      text:
        result.kind === 'uncertain'
          ? 'Não foi possível confirmar a cópia. Ela pode ter sido criada. Confira a lista antes de tentar de novo.'
          : `Não foi possível duplicar ${item.name}.`,
    })
  }

  async function duplicateSelected() {
    if (duplicating || bulkPending || pending || form || selectedIds.size === 0) {
      return
    }
    const items = products.filter(item => selectedIds.has(item.id))
    setDuplicating(true)
    let created = 0
    let failed = 0
    for (const item of items) {
      if (item.category?.id == null) {
        failed += 1
        continue
      }
      try {
        const result = await createProduct(copyPayload(item))
        if (result.kind === 'ok') created += 1
        else failed += 1
      } catch {
        failed += 1
      }
    }
    if (!mounted.current) return
    setDuplicating(false)
    setSelectedIds(new Set())
    reload()
    setAlert({
      tone: failed ? 'error' : 'success',
      text: failed
        ? `${created} cópia(s) criada(s); ${failed} falharam. Confira a lista antes de tentar de novo.`
        : `${created} cópia(s) criada(s).`,
    })
  }

  async function setSelectedActive(isActive) {
    if (
      bulkPending
      || duplicating
      || pending
      || form
      || selectedIds.size === 0
    ) {
      return
    }
    const ids = [...selectedIds]
    setBulkPending(true)
    let updated = 0
    let failed = 0
    for (const id of ids) {
      try {
        const result = await updateProduct(id, { is_active: isActive })
        if (result.kind === 'ok') updated += 1
        else failed += 1
      } catch {
        failed += 1
      }
    }
    if (!mounted.current) return
    setBulkPending(false)
    setSelectedIds(new Set())
    reload()
    const action = isActive ? 'ativado(s)' : 'desativado(s)'
    setAlert({
      tone: failed ? 'error' : 'success',
      text: failed
        ? `${updated} produto(s) ${action}; ${failed} falharam. Confira a lista antes de tentar de novo.`
        : `${updated} produto(s) ${action}.`,
    })
  }

  async function uploadImage(file, operationId) {
    const requestedId = selected.id
    const epoch = imageEpoch.current + 1
    imageEpoch.current = epoch
    const result = await uploadProductImage(
      requestedId, file, operationId,
    )
    if (
      result.kind === 'ok'
      && imageEpoch.current === epoch
      && selectedIdRef.current === requestedId
    ) {
      setSelected(current => {
        if (!current || current.id !== requestedId) return current
        const base = current.images ?? (current.image ? [current.image] : [])
        return {
          ...current,
          image: result.image,
          images: [
            result.image,
            ...base.filter(item => item.id !== result.image.id),
          ],
        }
      })
      reload()
    }
    return result
  }

  function addGalleryFiles(files) {
    const entries = files.map(file => ({
      file,
      operationId: newOperationId(),
    }))
    if (entries.length > 0) {
      setGalleryPending(current => [...current, ...entries])
      setAlert(null)
    }
  }

  function removeGalleryPending(index) {
    setGalleryPending(current => current.filter((_, position) => position !== index))
  }

  function galleryFailureText(result) {
    if (result.fields) {
      return Object.values(result.fields).flat().join(' ')
    }
    return adminErrorMessage(result.kind)
  }

  async function uploadGalleryPending(
    targetProductId, entries, { successText = '' } = {},
  ) {
    if (galleryBusy || entries.length === 0 || !targetProductId) return false
    setGalleryBusy(true)
    setAlert(null)
    let okCount = 0
    for (const entry of entries) {
      let result
      try {
        result = await addProductImage(
          targetProductId, entry.file, entry.operationId,
        )
      } catch {
        result = { kind: 'uncertain', status: 0 }
      }
      if (!mounted.current) return false
      if (result.kind === 'ok') {
        okCount += 1
        setGalleryPending(current => current.filter(
          item => item.operationId !== entry.operationId,
        ))
        setSelected(current => {
          if (!current || current.id !== targetProductId) return current
          return {
            ...current,
            image: result.cover ?? null,
            images: result.images,
          }
        })
        continue
      }
      if (result.kind === 'aborted') {
        setGalleryBusy(false)
        return false
      }
      if (
        ['uncertain', 'timeout', 'network', 'invalid_response'].includes(
          result.kind,
        )
      ) {
        setAlert({
          tone: 'error',
          text:
            'Não foi possível confirmar o envio das fotos. As fotos e as '
            + 'operações originais foram preservadas; tente novamente.',
        })
        setGalleryBusy(false)
        return false
      }
      const text = galleryFailureText(result)
      setAlert({
        tone: 'error',
        text: text || 'Não foi possível enviar as fotos.',
      })
      if (result.kind !== 'validation') {
        setGalleryPending(current => current.filter(
          item => item.operationId !== entry.operationId,
        ))
      }
      setGalleryBusy(false)
      return false
    }
    setGalleryBusy(false)
    reload()
    if (successText !== null) {
      setAlert({
        tone: 'success',
        text: successText || (
          okCount > 1 ? 'Fotos enviadas.' : 'Foto enviada.'
        ),
      })
    }
    return true
  }

  async function handleGalleryMutation(kind, assetId) {
    if (!selected || galleryBusy || pending) return
    const productId = selected.id
    setGalleryBusy(true)
    setAlert(null)
    let result
    try {
      result = kind === 'cover'
        ? await setProductImageCover(productId, assetId)
        : await removeProductImage(productId, assetId)
    } catch {
      result = { kind: 'network', status: 0 }
    }
    if (!mounted.current) return
    setGalleryBusy(false)
    if (result.kind === 'ok') {
      setSelected(current => (
        current && current.id === productId
          ? { ...current, image: result.cover ?? null, images: result.images }
          : current
      ))
      setAlert({
        tone: 'success',
        text: kind === 'cover' ? 'Capa atualizada.' : 'Foto removida.',
      })
      reload()
      return
    }
    setAlert({
      tone: 'error',
      text: galleryFailureText(result) || 'Não foi possível atualizar as fotos.',
    })
  }

  function handleRemoveProductImage(assetId) {
    return handleGalleryMutation('remove', assetId)
  }

  function handleSetProductCover(assetId) {
    return handleGalleryMutation('cover', assetId)
  }

  function handleUploadPendingGallery() {
    if (!selected) return
    uploadGalleryPending(selected.id, galleryPending, {})
  }

  async function refreshProductImage() {
    const result = await refreshSelectedNow()
    if (result.kind !== 'ok') return result
    return { kind: 'ok', image: result.product.image }
  }

  return (
    <section className="account-section admin-products" aria-labelledby="products-title">
      <div className="account-toolbar category-toolbar">
        <div>
          <p className="eyebrow">Catálogo</p>
          <h2 id="products-title">Produtos</h2>
          <p className="field-hint">
            Cadastre produtos e variantes. Criar um produto não o publica nem
            o torna comprável.
          </p>
        </div>
        <button
          className="account-submit"
          type="button"
          onClick={startCreate}
          disabled={pending || Boolean(form)}
        >
          Novo produto
        </button>
      </div>

      {alert && !form && <AuthAlert tone={alert.tone}>{alert.text}</AuthAlert>}

      <form className="account-form product-search" role="search" onSubmit={search}>
        <FormField
          id="product-search"
          label="Buscar produtos"
          type="search"
          value={query}
          onChange={event => setQuery(event.target.value)}
          placeholder="Nome, descrição, SKU ou rótulo da variante"
          autoComplete="off"
        />
        <FormField
          id="product-filter-category"
          label="Filtrar por categoria"
          as="select"
          value={filterCategory}
          onChange={event => setFilterCategory(event.target.value)}
          disabled={categoriesStatus === 'loading'}
        >
          <option value="">Todas</option>
          {categories.map(category => (
            <option key={category.id} value={category.id}>
              {category.path}
            </option>
          ))}
        </FormField>
        <FormField
          id="product-filter-active"
          label="Situação"
          as="select"
          value={filterActive}
          onChange={event => setFilterActive(event.target.value)}
        >
          <option value="">Todas</option>
          <option value="true">Ativos</option>
          <option value="false">Inativos</option>
        </FormField>
        <FormField
          id="product-ordering"
          label="Ordenar por"
          as="select"
          value={ordering}
          onChange={event => setOrdering(event.target.value)}
        >
          <option value="name">Nome A-Z</option>
          <option value="-name">Nome Z-A</option>
        </FormField>
        <div className="account-actions">
          <button className="account-secondary" type="submit">Buscar</button>
          {(query
            || filterCategory
            || filterActive
            || ordering !== 'name'
            || filters.q
            || filters.category
            || filters.isActive
            || filters.ordering !== 'name') && (
            <button className="account-secondary" type="button" onClick={clearSearch}>
              Limpar
            </button>
          )}
        </div>
      </form>

      {status === 'loading' && (
        <p className="account-pending" role="status">Carregando produtos…</p>
      )}
      {status === 'error' && (
        <>
          <AuthAlert tone="error">{adminErrorMessage(loadError?.kind)}</AuthAlert>
          <button className="account-secondary" type="button" onClick={reload}>
            Tentar de novo
          </button>
        </>
      )}

      {status === 'ready' && products.length === 0 && (
        <p className="account-pending">
          {filters.q || filters.category || filters.isActive
            ? 'Nenhum produto encontrado para estes filtros.'
            : 'Nenhum produto cadastrado ainda.'}
        </p>
      )}

      {status === 'ready' && products.length > 0 && (
        <>
          <div className="product-bulk" role="group" aria-label="Seleção de produtos">
            <label className="field field--check">
              <input
                type="checkbox"
                checked={allOnPageSelected}
                onChange={toggleAllOnPage}
                disabled={pending || bulkPending || duplicating || Boolean(form)}
              />
              Selecionar todos desta página
            </label>
            {selectedIds.size > 0 && (
              <>
                <span aria-live="polite">{selectedIds.size} selecionado(s)</span>
                <div className="product-bulk__actions">
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => setSelectedActive(true)}
                    disabled={pending || bulkPending || duplicating || Boolean(form)}
                  >
                    Ativar
                  </button>
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => setSelectedActive(false)}
                    disabled={pending || bulkPending || duplicating || Boolean(form)}
                  >
                    Desativar
                  </button>
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={duplicateSelected}
                    disabled={pending || bulkPending || duplicating || Boolean(form)}
                  >
                    Duplicar selecionados
                  </button>
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => setSelectedIds(new Set())}
                    disabled={pending || bulkPending || duplicating}
                  >
                    Limpar seleção
                  </button>
                </div>
              </>
            )}
          </div>
          <div className="product-table">
            <div className="product-table-header" aria-hidden="true">
              <span>Produto</span>
              <span>Categoria</span>
              <span>Variantes</span>
              <span>Situação</span>
              <span>Ações</span>
            </div>
            {products.map(product => (
              <div className="product-row" key={product.id}>
                <div className="product-identity">
                  <input
                    className="product-select"
                    type="checkbox"
                    aria-label={`Selecionar ${product.name}`}
                    checked={selectedIds.has(product.id)}
                    onChange={() => toggleSelected(product.id)}
                    disabled={pending || bulkPending || duplicating || Boolean(form)}
                  />
                  <ProductThumb
                    key={product.image?.url ?? 'empty'}
                    image={product.image}
                  />
                  <div className="product-identity__text">
                    <strong>{product.name}</strong>
                    {product.description && <span>{product.description}</span>}
                  </div>
                </div>
                <div className="product-category">
                  <span>{product.category.path || product.category.name}</span>
                  {!product.category.effective_active && (
                    <span className="category-blocked-reason">
                      Bloqueada
                      {product.category.blocked_by
                        ? ` por ${product.category.blocked_by.name}`
                        : ''}
                    </span>
                  )}
                </div>
                <p className="product-variant-count">
                  <strong>{product.variant_count}</strong>
                  <span>{product.variant_count === 1 ? 'variante' : 'variantes'}</span>
                </p>
                <span
                  className={
                    product.is_active
                      ? 'category-badge category-badge--active'
                      : 'category-badge category-badge--inactive'
                  }
                >
                  {product.is_active ? 'Ativo' : 'Inativo'}
                </span>
                <div className="product-actions">
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => openProductModal(product, 'product')}
                    disabled={pending || duplicating || Boolean(form)}
                  >
                    Editar
                  </button>
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => openProductModal(product, 'variants')}
                    disabled={pending || duplicating || Boolean(form)}
                  >
                    Variantes
                  </button>
                  <button
                    className="account-secondary"
                    type="button"
                    aria-label={`Duplicar ${product.name}`}
                    onClick={() => duplicateOne(product)}
                    disabled={pending || bulkPending || duplicating || Boolean(form)}
                  >
                    Duplicar
                  </button>
                </div>
              </div>
            ))}
          </div>
          <div className="pagination">
            <button
              className="account-secondary"
              type="button"
              onClick={() => changePage(Math.max(1, page - 1))}
              disabled={page <= 1 || refreshing}
            >
              Anterior
            </button>
            <span>
              Página {list.page} de {Math.max(1, list.pages)} · {list.count} produto(s)
            </span>
            <button
              className="account-secondary"
              type="button"
              onClick={() => changePage(page + 1)}
              disabled={page >= list.pages || refreshing}
            >
              Próxima
            </button>
          </div>
        </>
      )}

      {form && (
        <ProductEditorModal
          title={form.id ? (form.name.trim() || 'Editar produto') : 'Novo produto'}
          eyebrow={form.id ? 'Editar produto' : 'Novo produto'}
          tab={modalTab}
          onTab={setModalTab}
          showVariantsTab={Boolean(form.id)}
          onClose={closeForm}
          closeDisabled={pending || galleryBusy}
          alert={alert}
          productPanel={(
            <>
              {form.id && (
                <>
                  {selectedStatus === 'loading' && (
                    <p className="account-pending" role="status">
                      Carregando imagem do produto…
                    </p>
                  )}
                  {selectedStatus === 'error' && (
                    <>
                      <AuthAlert tone="error">
                        {adminErrorMessage(selectedError?.kind)}
                      </AuthAlert>
                      <button
                        className="account-secondary"
                        type="button"
                        onClick={reloadSelected}
                      >
                        Tentar de novo
                      </button>
                    </>
                  )}
                  {selectedStatus === 'ready' && selected && (
                    <>
                      <ProductImageField
                        id="product-image"
                        label={`Imagem de ${selected.name}`}
                        image={selected.image}
                        disabled={pending}
                        recoveryKey={imageRecoveryKey(user?.id, selected.id)}
                        onUpload={uploadImage}
                        onRefresh={refreshProductImage}
                      />
                      <ImageGalleryField
                        id="product-gallery"
                        label={`Galeria de ${selected.name}`}
                        images={
                          selected.images
                          ?? (selected.image ? [selected.image] : [])
                        }
                        coverId={selected.image?.id ?? null}
                        pendingFiles={galleryPending}
                        disabled={pending}
                        busy={galleryBusy}
                        onAddFiles={addGalleryFiles}
                        onRemovePending={removeGalleryPending}
                        onUpload={handleUploadPendingGallery}
                        onRemoveImage={handleRemoveProductImage}
                        onSetCover={handleSetProductCover}
                        hint="Até 8 fotos. A primeira é a capa."
                      />
                    </>
                  )}
                </>
              )}
              {!form.id && (
                <ImageGalleryField
                  id="product-gallery-new"
                  label="Fotos do produto"
                  images={[]}
                  pendingFiles={galleryPending}
                  disabled={pending}
                  busy={galleryBusy}
                  canUpload={false}
                  onAddFiles={addGalleryFiles}
                  onRemovePending={removeGalleryPending}
                  hint="Até 8 fotos. Elas serão enviadas ao criar o produto."
                />
              )}
              <form
                className="account-form category-form product-form"
                onSubmit={handleSubmit}
                ref={formRef}
                noValidate
              >
                <FormField
                  id="product-name"
                  label="Nome"
                  value={form.name}
                  onChange={event => updateField('name', event.target.value)}
                  error={fieldText(formErrors.name)}
                  maxLength="120"
                  disabled={pending}
                  autoComplete="off"
                />
                <FormField
                  id="product-description"
                  label="Descrição"
                  as="textarea"
                  rows="3"
                  value={form.description}
                  onChange={event => updateField('description', event.target.value)}
                  error={fieldText(formErrors.description)}
                  maxLength="2000"
                  disabled={pending}
                />
                <FormField
                  id="product-category"
                  label="Categoria"
                  as="select"
                  value={form.category_id}
                  onChange={event => updateField('category_id', event.target.value)}
                  error={fieldText(formErrors.category)}
                  disabled={pending || categoriesStatus === 'loading'}
                >
                  <option value="">Selecione…</option>
                  {categoryOptions.map(category => (
                    <option key={category.id} value={category.id}>
                      {category.path}
                      {category.effective_active ? '' : ' — indisponível'}
                    </option>
                  ))}
                  {form.category_id && !hasCurrentCategory && (
                    <option value={form.category_id}>Categoria atual (indisponível)</option>
                  )}
                </FormField>
                {categoriesStatus === 'error' && (
                  <AuthAlert tone="error">
                    {adminErrorMessage(categoriesError?.kind)}{' '}
                    <button
                      className="account-secondary"
                      type="button"
                      onClick={() => setCategoriesAttempt(value => value + 1)}
                    >
                      Tentar de novo
                    </button>
                  </AuthAlert>
                )}
                {formErrors.non_field_errors && (
                  <AuthAlert tone="error">
                    {fieldText(formErrors.non_field_errors)}
                  </AuthAlert>
                )}
                <label className="field field--check">
                  <input
                    type="checkbox"
                    checked={form.is_active}
                    onChange={event => updateField('is_active', event.target.checked)}
                    disabled={pending}
                  />
                  Produto ativo
                </label>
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
                    {pending ? 'Salvando…' : form.id ? 'Salvar produto' : 'Criar produto'}
                  </button>
                </div>
              </form>
            </>
          )}
          variantsPanel={(
            <>
              {selectedStatus === 'loading' && (
                <p className="account-pending" role="status">
                  Carregando produto…
                </p>
              )}
              {selectedStatus === 'error' && (
                <>
                  <AuthAlert tone="error">
                    {adminErrorMessage(selectedError?.kind)}
                  </AuthAlert>
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={reloadSelected}
                  >
                    Tentar de novo
                  </button>
                </>
              )}
              {selectedStatus === 'ready' && selected && (
                <ProductVariants
                  key={selected.id}
                  userId={user?.id}
                  product={selected}
                  disabled={pending}
                  onChanged={handleChanged}
                  refreshProduct={refreshSelectedNow}
                  onMessage={setAlert}
                />
              )}
            </>
          )}
        />
      )}
    </section>
  )
}
