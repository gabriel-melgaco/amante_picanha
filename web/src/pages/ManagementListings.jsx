import { useEffect, useRef, useState } from 'react'
import { useAuth } from '../auth/useAuth.js'
import {
  fetchListings,
  runListingAction,
} from '../api/managementListings.js'
import { newOperationId } from '../api/managementProducts.js'
import { formatBRL } from '../lib/cart.js'
import {
  BULK_ACTIONS,
  bulkActionSummary,
  eligibleForBulkAction,
} from '../lib/listingBulkActions.js'
import { loadPending } from '../lib/listingPending.js'
import AuthAlert from '../components/AuthAlert.jsx'
import FormField from '../components/FormField.jsx'
import ListingEditor, { STATE_LABELS } from '../components/ListingEditor.jsx'
import ProductEditorModal from '../components/ProductEditorModal.jsx'
import { adminErrorMessage } from '../components/managementMessages.js'
import KitManagement from './KitManagement.jsx'

const PAGE_SIZE = 20
const LISTING_TABS = [
  { id: 'published', label: 'Publicados' },
  { id: 'drafts', label: 'Rascunhos' },
  { id: 'ended', label: 'Encerrados' },
]

function IndividualListingsIcon() {
  return (
    <svg aria-hidden="true" focusable="false" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <path d="M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8Z" />
      <circle cx="7.5" cy="7.5" r="1.5" />
    </svg>
  )
}

function KitsIcon() {
  return (
    <svg aria-hidden="true" focusable="false" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <path d="m12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Z" />
      <path d="m4.3 7.6 7.7 4.3 7.7-4.3" />
      <path d="M12 12v9" />
    </svg>
  )
}

function formatWindow(listing) {
  if (!listing.starts_at && !listing.ends_at) return 'Sem janela'
  const format = value => (
    value ? new Date(value).toLocaleString('pt-BR') : 'sem fim'
  )
  return `${format(listing.starts_at)} → ${format(listing.ends_at)}`
}

export default function ManagementListings() {
  const { refresh, user } = useAuth()
  const [pendingOperation, setPendingOperation] = useState(
    () => loadPending(user?.id),
  )
  const [listings, setListings] = useState([])
  const [list, setList] = useState({ count: 0, page: 1, pages: 0 })
  const [query, setQuery] = useState('')
  const [filters, setFilters] = useState({ q: '', group: 'published' })
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState('loading')
  const [loadError, setLoadError] = useState(null)
  const [refreshing, setRefreshing] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const [editor, setEditor] = useState(null)
  const [editorBusy, setEditorBusy] = useState(false)
  const [catalogMode, setCatalogMode] = useState('listings')
  const [selectedIds, setSelectedIds] = useState(() => new Set())
  const [bulkPending, setBulkPending] = useState(false)
  const [bulkAlert, setBulkAlert] = useState(null)
  const request = useRef(null)
  const mounted = useRef(true)
  const bulkBlocked = (
    bulkPending || Boolean(editor) || Boolean(pendingOperation)
  )
  const selectedItems = listings.filter(item => selectedIds.has(item.id))
  const allOnPageSelected = (
    listings.length > 0 && listings.every(item => selectedIds.has(item.id))
  )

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
    fetchListings({
      q: filters.q,
      group: filters.group,
      page,
      pageSize: PAGE_SIZE,
      signal: controller.signal,
    }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        setRefreshing(false)
        if (result.kind === 'ok') {
          if (result.listings.length === 0 && page > 1) {
            // The last item left this page (filter or another session):
            // step back instead of showing an empty page.
            setRefreshing(false)
            setSelectedIds(new Set())
            setPage(Math.max(1, Math.min(page - 1, result.pages || 1)))
            return
          }
          setListings(result.listings)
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

  function reload() {
    setSelectedIds(new Set())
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
    setSelectedIds(new Set())
  }

  function clearSearch() {
    setQuery('')
    setFilters(current => ({ ...current, q: '' }))
    setPage(1)
    setSelectedIds(new Set())
  }

  function selectGroup(group) {
    setFilters(current => ({ ...current, group }))
    setPage(1)
    setSelectedIds(new Set())
  }

  function selectCatalogMode(mode) {
    if (mode === catalogMode) return
    setSelectedIds(new Set())
    setCatalogMode(mode)
  }

  function changePage(next) {
    setSelectedIds(new Set())
    setPage(next)
  }

  function clearSelection() {
    setSelectedIds(new Set())
  }

  function toggleSelected(id) {
    setSelectedIds(current => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function toggleAllOnPage() {
    setSelectedIds(current => {
      const next = new Set(current)
      if (allOnPageSelected) {
        listings.forEach(item => next.delete(item.id))
      } else {
        listings.forEach(item => next.add(item.id))
      }
      return next
    })
  }

  async function runBulkAction(action) {
    if (bulkBlocked || selectedItems.length === 0) return
    const eligible = selectedItems.filter(item => (
      eligibleForBulkAction(action, item.state)
    ))
    const skipped = selectedItems.length - eligible.length
    if (eligible.length === 0) return
    setBulkPending(true)
    setBulkAlert(null)
    let done = 0
    let failed = 0
    for (const item of eligible) {
      let result
      try {
        result = await runListingAction(item.id, action, {
          operationId: newOperationId(),
        })
      } catch {
        result = { kind: 'uncertain', status: 0 }
      }
      if (!mounted.current) return
      if (result.kind === 'ok') done += 1
      else failed += 1
    }
    if (!mounted.current) return
    setBulkPending(false)
    reload()
    setBulkAlert({
      tone: failed ? 'error' : 'success',
      text: bulkActionSummary({
        action,
        done,
        failed,
        skipped,
        noun: 'anúncio(s)',
      }),
    })
  }

  const activeTab = (
    LISTING_TABS.find(tab => tab.id === filters.group) ?? LISTING_TABS[0]
  )

  const stateCounts = listings.reduce((counts, item) => {
    counts[item.state] = (counts[item.state] ?? 0) + 1
    return counts
  }, {})

  const typeSwitch = (
    <div
      className="listing-type-switch"
      role="tablist"
      aria-label="Tipo de anúncio"
    >
      <button
        type="button"
        role="tab"
        aria-selected={catalogMode === 'listings'}
        onClick={() => selectCatalogMode('listings')}
      >
        <IndividualListingsIcon />
        Anúncios individuais
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={catalogMode === 'kits'}
        onClick={() => selectCatalogMode('kits')}
      >
        <KitsIcon />
        Kits
      </button>
    </div>
  )

  return (
    <section className="account-section admin-listings" aria-labelledby="listings-title">
      {catalogMode === 'kits' ? (
        <KitManagement
          key={`kits:${user?.id ?? 'anonymous'}`}
          userId={user?.id ?? null}
          typeSwitch={typeSwitch}
        />
      ) : (
        <>
      <div className="account-toolbar category-toolbar">
        <div>
          <p className="eyebrow">Catálogo</p>
          <h2 id="listings-title">Anúncios</h2>
          <p className="field-hint">
            Um anúncio é uma campanha de um produto com variantes escolhidas.
            Rascunhos não aparecem na vitrine.
          </p>
        </div>
        <button
          className={`account-submit${pendingOperation ? ' account-submit--pending' : ''}`}
          type="button"
          onClick={() => setEditor({
            key: Date.now(),
            id: pendingOperation ? pendingOperation.listingId ?? null : null,
          })}
          disabled={Boolean(editor) || bulkPending}
        >
          {pendingOperation ? 'Retomar operação pendente' : 'Novo anúncio'}
        </button>
      </div>

      {typeSwitch}

      {pendingOperation && !editor && (
        <AuthAlert tone="error">
          Há uma operação pendente de verificação para este administrador.
          Retome-a antes de criar ou editar outro anúncio.
        </AuthAlert>
      )}
      {bulkAlert && (
        <AuthAlert tone={bulkAlert.tone}>{bulkAlert.text}</AuthAlert>
      )}

      <div
        className="listing-tabs"
        role="tablist"
        aria-label="Situação dos anúncios"
      >
        {LISTING_TABS.map(tab => (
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
          id="listing-search"
          label="Buscar anúncios"
          type="search"
          value={query}
          onChange={event => setQuery(event.target.value)}
          placeholder="Produto, slug ou categoria"
          autoComplete="off"
        />
        <div className="account-actions">
          <button className="account-secondary" type="submit">Buscar</button>
          {(query || filters.q) && (
            <button
              className="account-secondary"
              type="button"
              onClick={clearSearch}
            >
              Limpar
            </button>
          )}
        </div>
      </form>

      {status === 'ready' && (
        <div className="listing-summary" aria-live="polite">
          <strong>{list.count}</strong> anúncio(s)
          {Object.entries(stateCounts).map(([state, count]) => (
            <span key={state} className={`listing-badge listing-badge--${state}`}>
              {STATE_LABELS[state]}: {count}
            </span>
          ))}
          <span className="field-hint">contagem da página atual</span>
        </div>
      )}

      {status === 'loading' && (
        <p className="account-pending" role="status">Carregando anúncios…</p>
      )}
      {status === 'error' && (
        <>
          <AuthAlert tone="error">{adminErrorMessage(loadError?.kind)}</AuthAlert>
          <button className="account-secondary" type="button" onClick={reload}>
            Tentar de novo
          </button>
        </>
      )}

      {status === 'ready' && listings.length === 0 && (
        <p className="account-pending">
          {filters.q
            ? `Nenhum anúncio encontrado em ${activeTab.label.toLowerCase()}.`
            : `Nenhum anúncio em ${activeTab.label.toLowerCase()}.`}
        </p>
      )}

      {status === 'ready' && listings.length > 0 && (
        <>
          <div
            className="product-bulk"
            role="group"
            aria-label="Seleção de anúncios"
          >
            <label className="field field--check">
              <input
                type="checkbox"
                checked={allOnPageSelected}
                onChange={toggleAllOnPage}
                disabled={bulkBlocked}
              />
              Selecionar todos desta página
            </label>
            {selectedItems.length > 0 && (
              <>
                <span aria-live="polite">
                  {selectedItems.length} selecionado(s)
                </span>
                <div className="product-bulk__actions">
                  {BULK_ACTIONS.map(item => (
                    <button
                      key={item.action}
                      className="account-secondary"
                      type="button"
                      onClick={() => runBulkAction(item.action)}
                      disabled={
                        bulkBlocked
                        || !selectedItems.some(listing => (
                          eligibleForBulkAction(item.action, listing.state)
                        ))
                      }
                    >
                      {item.label}
                    </button>
                  ))}
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={clearSelection}
                    disabled={bulkBlocked}
                  >
                    Limpar seleção
                  </button>
                </div>
              </>
            )}
          </div>
          <div className="product-table listing-table">
            <div className="product-table-header" aria-hidden="true">
              <span>Anúncio</span>
              <span>Categoria</span>
              <span>Variantes</span>
              <span>Janela</span>
              <span>Situação</span>
              <span>Ações</span>
            </div>
            {listings.map(listing => (
              <div className="product-row" key={listing.id}>
                <div className="product-identity">
                  <input
                    className="product-select"
                    type="checkbox"
                    aria-label={`Selecionar ${listing.product.name}`}
                    checked={selectedIds.has(listing.id)}
                    onChange={() => toggleSelected(listing.id)}
                    disabled={bulkBlocked}
                  />
                  <div className="product-identity__text">
                    <strong>{listing.product.name}</strong>
                    <span>{listing.slug}</span>
                    <span className="listing-row-info">
                      {listing.price_from
                        ? formatBRL(listing.price_from)
                        : 'Sem preço'}
                      {listing.discount_percent
                        ? ` · oferta -${listing.discount_percent}%`
                        : ''}
                      {listing.sold_out ? ' · Esgotado' : ''}
                      {listing.featured ? ' · Destaque' : ''}
                    </span>
                  </div>
                </div>
                <div className="product-category">
                  <span>
                    {listing.product.category.path
                      || listing.product.category.name}
                  </span>
                  {!listing.product.category.effective_active && (
                    <span className="category-blocked-reason">Bloqueada</span>
                  )}
                </div>
                <p className="product-variant-count">
                  <strong>{listing.variant_count}</strong>
                  <span>{listing.variant_count === 1 ? 'variante' : 'variantes'}</span>
                </p>
                <p className="listing-window">{formatWindow(listing)}</p>
                <span className={`listing-badge listing-badge--${listing.state}`}>
                  {STATE_LABELS[listing.state]}
                </span>
                <div className="product-actions">
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => setEditor({ key: Date.now(), id: listing.id })}
                    disabled={
                      bulkPending
                      || Boolean(editor)
                      || Boolean(
                        pendingOperation
                        && pendingOperation.listingId !== listing.id,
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
              onClick={() => changePage(Math.max(1, page - 1))}
              disabled={page <= 1 || refreshing || bulkPending}
            >
              Anterior
            </button>
            <span>
              Página {list.page} de {Math.max(1, list.pages)} · {list.count} anúncio(s)
            </span>
            <button
              className="account-secondary"
              type="button"
              onClick={() => changePage(page + 1)}
              disabled={page >= list.pages || refreshing || bulkPending}
            >
              Próxima
            </button>
          </div>
        </>
      )}

      {editor && (
        <ProductEditorModal
          title={editor.id ? 'Editar anúncio' : 'Novo anúncio'}
          eyebrow="Anúncio"
          onClose={closeEditor}
          closeDisabled={editorBusy}
          productPanel={(
            <ListingEditor
              key={editor.key}
              listingId={editor.id}
              userId={user?.id}
              initialPending={pendingOperation}
              onChanged={reload}
              onDeleted={() => {
                closeEditor()
                reload()
              }}
              onBusyChange={setEditorBusy}
              onPendingChange={setPendingOperation}
            />
          )}
        />
      )}
        </>
      )}
    </section>
  )
}
