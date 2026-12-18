import { useEffect, useRef, useState } from 'react'
import { fetchKits } from '../api/managementKits.js'
import { formatBRL } from '../lib/cart.js'
import { loadKitPending } from '../lib/kitPending.js'
import AuthAlert from '../components/AuthAlert.jsx'
import FormField from '../components/FormField.jsx'
import ProductEditorModal from '../components/ProductEditorModal.jsx'
import KitEditor from '../components/KitEditor.jsx'
import { adminErrorMessage } from '../components/managementMessages.js'

const PAGE_SIZE = 20
const TABS = [
  { id: 'all', label: 'Todos' },
  { id: 'drafts', label: 'Rascunhos' },
  { id: 'published', label: 'Publicados' },
  { id: 'ended', label: 'Encerrados' },
]
const STATE_LABELS = {
  draft: 'Rascunho',
  scheduled: 'Agendado',
  published: 'Publicado',
  paused: 'Pausado',
  ended: 'Encerrado',
}

function formatWindow(kit) {
  if (!kit.starts_at && !kit.ends_at) return 'Sem janela'
  const format = value => (
    value ? new Date(value).toLocaleString('pt-BR') : 'sem fim'
  )
  return `${format(kit.starts_at)} → ${format(kit.ends_at)}`
}

export default function KitManagement({ userId = null, typeSwitch = null }) {
  const [pendingKit, setPendingKit] = useState(
    () => loadKitPending(userId),
  )
  const [kits, setKits] = useState([])
  const [list, setList] = useState({ count: 0, page: 1, pages: 0 })
  const [query, setQuery] = useState('')
  const [filters, setFilters] = useState({ q: '', group: 'all' })
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState('loading')
  const [loadError, setLoadError] = useState(null)
  const [refreshing, setRefreshing] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [editor, setEditor] = useState(null)
  const [editorBusy, setEditorBusy] = useState(false)
  const request = useRef(null)
  const mounted = useRef(true)

  useEffect(() => {
    setPendingKit(loadKitPending(userId))
    setEditor(null)
    setEditorBusy(false)
  }, [userId])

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
    fetchKits({
      q: filters.q,
      group: filters.group === 'all' ? '' : filters.group,
      page,
      pageSize: PAGE_SIZE,
      signal: controller.signal,
    }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        setRefreshing(false)
        if (result.kind === 'ok') {
          if (result.kits.length === 0 && page > 1) {
            setPage(Math.max(1, Math.min(page - 1, result.pages || 1)))
            return
          }
          setKits(result.kits)
          setList({
            count: result.count,
            page: result.page,
            pages: result.pages,
          })
          setStatus('ready')
          setLoadError(null)
          return
        }
        if (result.kind === 'aborted') return
        setLoadError(result)
        setStatus(current => (current === 'ready' ? 'ready' : 'error'))
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setRefreshing(false)
        setLoadError({ kind: 'network' })
        setStatus(current => (current === 'ready' ? 'ready' : 'error'))
      },
    )
    return () => controller.abort()
  }, [filters, page, attempt, userId])

  function reload() {
    setAttempt(value => value + 1)
  }

  function closeEditor() {
    setEditor(null)
    setEditorBusy(false)
  }

  function search(event) {
    event.preventDefault()
    setFilters(current => ({ ...current, q: query.trim() }))
    setPage(1)
  }

  function selectGroup(group) {
    setFilters(current => ({ ...current, group }))
    setPage(1)
  }

  return (
    <section className="kit-management" aria-labelledby="kits-title">
      <div className="account-toolbar category-toolbar">
        <div>
          <p className="eyebrow">Catálogo</p>
          <h3 id="kits-title">Kits</h3>
          <p className="field-hint">
            Kits têm preço próprio, composição fixa e foto própria. Kits
            publicados aparecem na vitrine sem compra online nesta fase.
          </p>
        </div>
        <button
          className={
            `account-submit${pendingKit ? ' account-submit--pending' : ''}`
          }
          type="button"
          onClick={() => setEditor({
            key: Date.now(),
            id: pendingKit?.kitId ?? null,
            initialPending: pendingKit,
          })}
          disabled={Boolean(editor)}
        >
          {pendingKit ? 'Retomar operação pendente' : 'Novo kit'}
        </button>
      </div>

      {typeSwitch}

      {pendingKit && !editor && (
        <AuthAlert tone="error">
          Há uma operação de kit pendente para este administrador. Retome-a
          antes de criar ou editar outro kit.
        </AuthAlert>
      )}

      <div className="listing-tabs" role="tablist" aria-label="Situação dos kits">
        {TABS.map(tab => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={filters.group === tab.id}
            onClick={() => selectGroup(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <form className="account-form product-search" role="search" onSubmit={search}>
        <FormField
          id="kit-search"
          label="Buscar kits"
          type="search"
          value={query}
          onChange={event => setQuery(event.target.value)}
          placeholder="Título, slug, categoria ou componente"
          autoComplete="off"
        />
        <div className="account-actions">
          <button className="account-secondary" type="submit">Buscar</button>
          {(query || filters.q) && (
            <button
              className="account-secondary"
              type="button"
              onClick={() => {
                setQuery('')
                setFilters(current => ({ ...current, q: '' }))
                setPage(1)
              }}
            >
              Limpar
            </button>
          )}
        </div>
      </form>

      {status === 'ready' && (
        <div className="listing-summary" aria-live="polite">
          <strong>{list.count}</strong> kit(s)
        </div>
      )}
      {status === 'loading' && (
        <p className="account-pending" role="status">Carregando kits…</p>
      )}
      {status === 'error' && (
        <>
          <AuthAlert tone="error">{adminErrorMessage(loadError?.kind)}</AuthAlert>
          <button className="account-secondary" type="button" onClick={reload}>
            Tentar de novo
          </button>
        </>
      )}
      {status === 'ready' && kits.length === 0 && (
        <p className="account-pending">
          Nenhum kit encontrado.
        </p>
      )}
      {status === 'ready' && kits.length > 0 && (
        <>
          <div className="product-table listing-table kit-table">
            <div className="product-table-header" aria-hidden="true">
              <span>Kit</span>
              <span>Categoria</span>
              <span>Itens</span>
              <span>Janela</span>
              <span>Situação</span>
              <span>Ações</span>
            </div>
            {kits.map(kit => (
              <div className="product-row" key={kit.id}>
                <div className="product-identity">
                  <div className="product-identity__text">
                    <strong>{kit.title}</strong>
                    <span>{kit.slug}</span>
                    <span className="listing-row-info">
                      {kit.price ? formatBRL(kit.price) : 'Sem preço'}
                      {kit.featured ? ' · Destaque' : ''}
                      {kit.image ? ' · Com foto' : ' · Sem foto'}
                    </span>
                  </div>
                </div>
                <div className="product-category">
                  <span>{kit.category.path || kit.category.name}</span>
                  {!kit.category.effective_active && (
                    <span className="category-blocked-reason">Bloqueada</span>
                  )}
                </div>
                <p className="product-variant-count">
                  <strong>{kit.items.length}</strong>
                  <span>{kit.items.length === 1 ? 'item' : 'itens'}</span>
                </p>
                <p className="listing-window">{formatWindow(kit)}</p>
                <span className={`listing-badge listing-badge--${kit.state}`}>
                  {STATE_LABELS[kit.state]}
                </span>
                <div className="product-actions">
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => setEditor({
                      key: Date.now(),
                      id: kit.id,
                      initialPending: null,
                    })}
                    disabled={
                      Boolean(editor)
                      || Boolean(
                        pendingKit
                        && (pendingKit.kitId ?? null) !== kit.id,
                      )
                    }
                  >
                    Editar
                  </button>
                </div>
              </div>
            ))}
          </div>
          <div className="pagination">
            <button
              className="account-secondary"
              type="button"
              onClick={() => setPage(value => Math.max(1, value - 1))}
              disabled={page <= 1 || refreshing}
            >
              Anterior
            </button>
            <span>
              Página {list.page} de {Math.max(1, list.pages)} · {list.count} kit(s)
            </span>
            <button
              className="account-secondary"
              type="button"
              onClick={() => setPage(value => value + 1)}
              disabled={page >= list.pages || refreshing}
            >
              Próxima
            </button>
          </div>
        </>
      )}

      {editor && (
        <ProductEditorModal
          title={editor.id ? 'Editar kit' : 'Novo kit'}
          eyebrow="Kit"
          onClose={closeEditor}
          closeDisabled={editorBusy}
          productPanel={(
            <KitEditor
              key={editor.key}
              kitId={editor.id}
              userId={userId}
              initialPending={editor.initialPending}
              onChanged={reload}
              onBusyChange={setEditorBusy}
              onPendingChange={setPendingKit}
            />
          )}
        />
      )}
    </section>
  )
}
