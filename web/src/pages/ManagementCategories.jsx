import { useEffect, useMemo, useRef, useState } from 'react'
import { useAuth } from '../auth/useAuth.js'
import {
  createCategory,
  fetchManagedCategories,
  updateCategory,
} from '../api/categories.js'
import AuthAlert from '../components/AuthAlert.jsx'

const PAGE_SIZE = 20

function normalize(value) {
  return value.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
}

function descendantsOf(categories, categoryId) {
  const found = new Set()
  let changed = true
  while (changed) {
    changed = false
    for (const category of categories) {
      if (
        category.parent_id === categoryId
        || found.has(category.parent_id)
      ) {
        if (!found.has(category.id)) {
          found.add(category.id)
          changed = true
        }
      }
    }
  }
  return found
}

function errorMessage(kind) {
  if (kind === 'anonymous') return 'Sua sessão expirou. Entre novamente para continuar.'
  if (kind === 'denied' || kind === 'forbidden') return 'Acesso administrativo negado.'
  if (kind === 'verification_required') return 'Confirme seu e-mail para continuar.'
  if (kind === 'inactive') return 'Sua conta está inativa.'
  if (kind === 'network' || kind === 'timeout') return 'Não foi possível conectar ao serviço de categorias.'
  if (kind === 'csrf') return 'A sessão de segurança expirou. Recarregue a página e tente de novo.'
  return 'Não foi possível carregar as categorias.'
}

function fieldText(messages) {
  if (Array.isArray(messages)) return messages.join(' ')
  return typeof messages === 'string' ? messages : ''
}

export default function ManagementCategories() {
  const { refresh } = useAuth()
  const [categories, setCategories] = useState([])
  const [status, setStatus] = useState('loading')
  const [loadError, setLoadError] = useState(null)
  const [refreshing, setRefreshing] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [filter, setFilter] = useState('')
  const [page, setPage] = useState(1)
  const [form, setForm] = useState(null)
  const [formErrors, setFormErrors] = useState({})
  const [alert, setAlert] = useState(null)
  const [pending, setPending] = useState(false)
  const [confirmId, setConfirmId] = useState(null)
  const [pendingId, setPendingId] = useState(null)
  const request = useRef(null)
  const mounted = useRef(true)
  const formRef = useRef(null)
  const formToken = useRef(0)
  const formKey = form ? (form.id ?? 'new') : null

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      request.current?.abort()
    }
  }, [])

  useEffect(() => {
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    setRefreshing(true)

    fetchManagedCategories({ signal: controller.signal }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        setRefreshing(false)
        if (result.kind === 'ok') {
          setCategories(result.categories)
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
  }, [attempt, refresh])

  useEffect(() => {
    if (!formKey) return
    formRef.current?.querySelector('input')?.focus()
  }, [formKey])

  useEffect(() => {
    if (!Object.keys(formErrors).length) return
    formRef.current?.querySelector('[aria-invalid="true"]')?.focus()
  }, [formErrors])

  const blockedIds = useMemo(
    () => (form?.id ? descendantsOf(categories, form.id) : new Set()),
    [categories, form?.id],
  )

  const parentOptions = useMemo(
    () => categories.filter(category => (
      !blockedIds.has(category.id)
      && category.id !== form?.id
    )),
    [categories, blockedIds, form?.id],
  )

  const filterNeedle = normalize(filter.trim())
  const filtered = useMemo(() => {
    if (!filterNeedle) return categories
    return categories.filter(category => (
      normalize(category.name).includes(filterNeedle)
      || normalize(category.slug).includes(filterNeedle)
      || normalize(category.path).includes(filterNeedle)
    ))
  }, [categories, filterNeedle])
  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE))
  const currentPage = Math.min(page, totalPages)
  const visibleCategories = filtered.slice(
    (currentPage - 1) * PAGE_SIZE,
    currentPage * PAGE_SIZE,
  )

  function reload() {
    setAttempt(value => value + 1)
  }

  function startCreate(parentId = '') {
    if (pending || pendingId) return
    formToken.current += 1
    setAlert(null)
    setFormErrors({})
    setConfirmId(null)
    setForm({
      token: formToken.current,
      id: null,
      name: '',
      description: '',
      slug: '',
      parent_id: parentId,
      sort_order: '0',
      is_active: true,
    })
  }

  function startEdit(category) {
    if (pending || pendingId) return
    formToken.current += 1
    setAlert(null)
    setFormErrors({})
    setConfirmId(null)
    setForm({
      token: formToken.current,
      id: category.id,
      name: category.name,
      description: category.description,
      slug: category.slug,
      parent_id: category.parent_id ?? '',
      sort_order: String(category.sort_order),
      is_active: category.is_active,
    })
  }

  function closeForm() {
    if (pending) return
    formToken.current = 0
    setForm(null)
    setFormErrors({})
    setAlert(null)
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

  function handleSubmit(event) {
    event.preventDefault()
    if (pending || pendingId || !form) return

    const errors = {}
    if (!form.name.trim()) errors.name = 'Informe o nome da categoria.'
    const sortOrder = Number(form.sort_order)
    if (
      !Number.isInteger(sortOrder)
      || sortOrder < 0
      || sortOrder > 2147483647
    ) {
      errors.sort_order = 'Informe um inteiro entre 0 e 2147483647.'
    }
    if (Object.keys(errors).length) {
      setFormErrors(errors)
      return
    }

    const payload = {
      name: form.name.trim(),
      description: form.description.trim(),
      parent: form.parent_id === '' ? null : Number(form.parent_id),
      sort_order: sortOrder,
      is_active: form.is_active,
    }
    if (form.slug.trim()) payload.slug = form.slug.trim()

    const token = form.token
    setPending(true)
    setFormErrors({})
    setAlert(null)
    const requestPromise = form.id
      ? updateCategory(form.id, payload)
      : createCategory(payload)

    requestPromise.then(result => {
      if (!mounted.current || token !== formToken.current) return
      setPending(false)
      if (result.kind === 'ok') {
        formToken.current = 0
        setAlert({
          tone: 'success',
          message: form.id
            ? 'Categoria atualizada.'
            : 'Categoria criada.',
        })
        setForm(null)
        reload()
        return
      }
      if (result.kind === 'uncertain') {
        setAlert({
          tone: 'error',
          message: 'Não foi possível confirmar se a categoria foi salva. Atualize a lista antes de tentar de novo.',
        })
        return
      }
      if (result.kind === 'validation') {
        const next = {}
        for (const [field, messages] of Object.entries(result.fields ?? {})) {
          if (field === 'non_field_errors') continue
          next[field] = fieldText(messages)
        }
        setFormErrors(next)
        if (result.fields?.non_field_errors) {
          setAlert({
            tone: 'error',
            message: fieldText(result.fields.non_field_errors),
          })
        }
        return
      }
      if (result.kind === 'slug_conflict') {
        setFormErrors({ slug: 'Este slug já está em uso.' })
        return
      }
      if (result.kind === 'conflict') {
        setAlert({
          tone: 'error',
          message: 'A categoria mudou enquanto você editava. Atualize a lista e tente de novo.',
        })
        return
      }
      setAlert({ tone: 'error', message: errorMessage(result.kind) })
    }).catch(() => {
      if (!mounted.current || token !== formToken.current) return
      setPending(false)
      setAlert({
        tone: 'error',
        message: 'Não foi possível confirmar se a categoria foi salva. Atualize a lista antes de tentar de novo.',
      })
    })
  }

  function requestToggle(category) {
    if (pending || pendingId) return
    setAlert(null)
    if (category.is_active) {
      setConfirmId(category.id)
      return
    }
    toggle(category, true)
  }

  function toggle(category, nextActive) {
    if (pending || pendingId) return
    setPendingId(category.id)
    setAlert(null)
    updateCategory(category.id, { is_active: nextActive }).then(result => {
      if (!mounted.current) return
      setPendingId(null)
      setConfirmId(null)
      if (result.kind === 'ok') {
        setAlert({
          tone: 'success',
          message: nextActive
            ? 'Categoria ativada.'
            : 'Categoria inativada. As subcategorias também ficaram indisponíveis.',
        })
        reload()
        return
      }
      if (result.kind === 'uncertain') {
        setAlert({
          tone: 'error',
          message: 'Não foi possível confirmar a alteração. Atualize a lista antes de tentar de novo.',
        })
        return
      }
      setAlert({ tone: 'error', message: errorMessage(result.kind) })
    }).catch(() => {
      if (!mounted.current) return
      setPendingId(null)
      setConfirmId(null)
      setAlert({
        tone: 'error',
        message: 'Não foi possível confirmar a alteração. Atualize a lista antes de tentar de novo.',
      })
    })
  }

  if (status === 'loading' && categories.length === 0) {
    return (
      <section className="account-section" aria-labelledby="categories-title">
        <h2 id="categories-title">Categorias</h2>
        <p className="account-pending" role="status">Carregando categorias…</p>
      </section>
    )
  }

  if (status === 'error') {
    return (
      <section className="account-section" aria-labelledby="categories-title">
        <h2 id="categories-title">Categorias</h2>
        <AuthAlert tone="error" autoFocus>
          {errorMessage(loadError?.kind)}
        </AuthAlert>
        <div className="account-actions">
          <button className="account-submit" type="button" onClick={reload}>
            Tentar de novo
          </button>
        </div>
      </section>
    )
  }

  const confirmation = confirmId
    ? categories.find(category => category.id === confirmId)
    : null
  const confirmationDescendants = confirmation
    ? descendantsOf(categories, confirmation.id)
    : new Set()

  return (
    <section className="account-section" aria-labelledby="categories-title" aria-busy={refreshing}>
      <div className="account-toolbar">
        <div>
          <h2 id="categories-title">Categorias</h2>
          <p className="field-hint">
            Organize a árvore do catálogo. Inativar uma categoria não altera o
            estado próprio das subcategorias.
          </p>
        </div>
        <button
          className="account-submit"
          type="button"
          onClick={() => startCreate()}
          disabled={pending || Boolean(pendingId)}
        >
          Nova categoria
        </button>
      </div>

      {loadError && (
        <AuthAlert tone="error" autoFocus>
          {errorMessage(loadError.kind)}
        </AuthAlert>
      )}
      {alert && <AuthAlert tone={alert.tone} autoFocus>{alert.message}</AuthAlert>}

      {form && (
        <form
          className="account-form category-form"
          ref={formRef}
          onSubmit={handleSubmit}
          noValidate
        >
          <h3>{form.id ? 'Editar categoria' : 'Nova categoria'}</h3>
          <div className="field-row">
            <div className="field">
              <label htmlFor="category-name">Nome</label>
              <input
                id="category-name"
                value={form.name}
                onChange={event => updateField('name', event.target.value)}
                maxLength={120}
                aria-required="true"
                aria-invalid={Boolean(formErrors.name)}
              />
              {formErrors.name && <p className="field-error">{formErrors.name}</p>}
            </div>
            <div className="field">
              <label htmlFor="category-slug">Slug</label>
              <input
                id="category-slug"
                value={form.slug}
                onChange={event => updateField('slug', event.target.value)}
                maxLength={80}
                aria-invalid={Boolean(formErrors.slug)}
                aria-describedby="category-slug-hint"
              />
              <p className="field-hint" id="category-slug-hint">
                {form.id ? 'Mudar o nome não altera o slug.' : 'Em branco, o slug é gerado a partir do nome.'}
              </p>
              {formErrors.slug && <p className="field-error">{formErrors.slug}</p>}
            </div>
          </div>
          <div className="field">
            <label htmlFor="category-description">Descrição</label>
            <textarea
              id="category-description"
              value={form.description}
              onChange={event => updateField('description', event.target.value)}
              maxLength={2000}
              rows={3}
              aria-invalid={Boolean(formErrors.description)}
            />
            {formErrors.description && <p className="field-error">{formErrors.description}</p>}
          </div>
          <div className="field-row">
            <div className="field">
              <label htmlFor="category-parent">Categoria pai</label>
              <select
                id="category-parent"
                value={form.parent_id}
                onChange={event => updateField('parent_id', event.target.value)}
                aria-invalid={Boolean(formErrors.parent)}
              >
                <option value="">Sem categoria pai (raiz)</option>
                {parentOptions.map(category => (
                  <option key={category.id} value={category.id}>
                    {category.path}
                    {!category.is_active
                      ? ' (inativa)'
                      : !category.effective_active
                        ? ' (bloqueada)'
                        : ''}
                  </option>
                ))}
              </select>
              {formErrors.parent && <p className="field-error">{formErrors.parent}</p>}
            </div>
            <div className="field">
              <label htmlFor="category-order">Ordem</label>
              <input
                id="category-order"
                type="number"
                min="0"
                step="1"
                value={form.sort_order}
                onChange={event => updateField('sort_order', event.target.value)}
                aria-invalid={Boolean(formErrors.sort_order)}
              />
              {formErrors.sort_order && <p className="field-error">{formErrors.sort_order}</p>}
            </div>
          </div>
          <div className="field field--check">
            <label htmlFor="category-active">
              <input
                id="category-active"
                type="checkbox"
                checked={form.is_active}
                onChange={event => updateField('is_active', event.target.checked)}
              />
              Categoria ativa
            </label>
          </div>
          <div className="account-actions">
            <button
              className="account-submit"
              type="submit"
              disabled={pending || Boolean(pendingId)}
            >
              {pending ? 'Salvando…' : form.id ? 'Salvar categoria' : 'Criar categoria'}
            </button>
            <button className="account-secondary" type="button" onClick={closeForm} disabled={pending}>
              Cancelar
            </button>
          </div>
        </form>
      )}

      {confirmation && (
        <div className="category-confirm" role="group" aria-label={`Confirmar inativação de ${confirmation.name}`}>
          <p>
            Inativar “{confirmation.name}”?
            {' '}
            {confirmationDescendants.size > 0
              ? 'Ela e todas as subcategorias ficarão indisponíveis no catálogo. O estado individual das subcategorias não será alterado.'
              : 'Ela deixará de aparecer no catálogo.'}
          </p>
          <div className="account-actions">
            <button
              className="account-submit"
              type="button"
              onClick={() => toggle(confirmation, false)}
              disabled={pending || pendingId === confirmation.id}
            >
              {pendingId === confirmation.id ? 'Inativando…' : 'Confirmar inativação'}
            </button>
            <button
              className="account-secondary"
              type="button"
              onClick={() => setConfirmId(null)}
              disabled={pending || pendingId === confirmation.id}
            >
              Cancelar
            </button>
          </div>
        </div>
      )}

      <div className="category-toolbar">
        <div className="field">
          <label htmlFor="category-filter">Buscar categorias</label>
          <input
            id="category-filter"
            type="search"
            value={filter}
            onChange={event => {
              setPage(1)
              setFilter(event.target.value)
            }}
            placeholder="Nome, slug ou caminho"
          />
        </div>
        <p className="field-hint" role="status">
          {filtered.length} de {categories.length} categorias
        </p>
        <button className="account-secondary" type="button" onClick={reload} disabled={refreshing}>
          {refreshing ? 'Atualizando…' : 'Atualizar lista'}
        </button>
      </div>

      {filtered.length === 0 ? (
        <p className="account-pending">
          {categories.length === 0
            ? 'Nenhuma categoria cadastrada.'
            : 'Nenhuma categoria corresponde à busca.'}
        </p>
      ) : (
        <div className="category-table">
          <div className="category-table-header" aria-hidden="true">
            <span>Categoria</span>
            <span>Estado próprio</span>
            <span>Disponibilidade</span>
            <span>Ações</span>
          </div>
          <ul className="category-list">
            {visibleCategories.map(category => {
              const ownLabel = category.is_active ? 'Ativa' : 'Inativa'
              const effectiveLabel = category.effective_active
                ? 'Disponível'
                : 'Indisponível'
              return (
                <li className="category-row" key={category.id}>
                  <div
                    className="category-row-main"
                    style={{ paddingLeft: `${Math.min(category.depth, 6) * 1.1}rem` }}
                  >
                    <h3>{category.name}</h3>
                    <p className="category-path">{category.path}</p>
                    <p className="category-description">
                      {category.description || 'Sem descrição.'}
                    </p>
                  </div>
                  <div className="category-state">
                    <span className={category.is_active ? 'category-badge category-badge--active' : 'category-badge category-badge--inactive'}>
                      {ownLabel}
                    </span>
                    {!category.is_active && category.blocked_by && (
                      <span className="category-blocked-reason">
                        Também bloqueada por {category.blocked_by.name}.
                      </span>
                    )}
                  </div>
                  <div className="category-availability">
                    <span className={category.effective_active ? 'category-badge category-badge--active' : 'category-badge category-badge--blocked'}>
                      {effectiveLabel}
                    </span>
                    {category.is_active && !category.effective_active && category.blocked_by && (
                      <span className="category-blocked-reason">
                        Bloqueada por {category.blocked_by.name}.
                      </span>
                    )}
                  </div>
                  <div className="category-row-actions">
                    <button className="account-secondary" type="button" onClick={() => startEdit(category)} disabled={pending || Boolean(pendingId)}>
                      Editar
                    </button>
                    <button className="account-secondary" type="button" onClick={() => startCreate(category.id)} disabled={pending || Boolean(pendingId)}>
                      Adicionar subcategoria
                    </button>
                    <button
                      className="account-secondary"
                      type="button"
                      onClick={() => requestToggle(category)}
                      disabled={pending || Boolean(pendingId)}
                    >
                      {pendingId === category.id
                        ? 'Salvando…'
                        : category.is_active ? 'Inativar' : 'Ativar'}
                    </button>
                  </div>
                </li>
              )
            })}
          </ul>
        </div>
      )}

      {filtered.length > 0 && (
        <div className="pagination">
          <button
            className="account-secondary"
            type="button"
            disabled={currentPage <= 1}
            onClick={() => setPage(Math.max(1, currentPage - 1))}
          >
            Anterior
          </button>
          <span>
            Página {currentPage} de {totalPages} · {filtered.length} categoria(s)
          </span>
          <button
            className="account-secondary"
            type="button"
            disabled={currentPage >= totalPages}
            onClick={() => setPage(currentPage + 1)}
          >
            Próxima
          </button>
        </div>
      )}
    </section>
  )
}
