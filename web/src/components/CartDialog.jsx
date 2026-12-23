import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { cartLineUnavailableMessage, formatBRL, formatCents } from '../lib/cart.js'
import { useCart } from '../lib/CartContext.jsx'
import { markCheckoutIntent } from '../lib/checkoutIntent.js'

const MAX_LINE_QUANTITY = 999

function CartThumbnail({ src }) {
  const [failedSrc, setFailedSrc] = useState(null)
  const failed = Boolean(src) && failedSrc === src
  if (!src || failed) {
    return (
      <span className="cart-thumb cart-thumb--empty" aria-hidden="true">
        Sem foto
      </span>
    )
  }
  return (
    <span className="cart-thumb" aria-hidden="true">
      <img
        src={src}
        alt=""
        width="64"
        height="64"
        onError={() => setFailedSrc(src)}
      />
    </span>
  )
}

export default function CartDialog({ status, onRetry }) {
  const {
    legacyMockItems = [],
    legacyListingItems = [],
    legacy = [],
    blocked,
    subtotalCents,
    listingItems = [],
    listingLines = [],
    listingStatus,
    retryListingItems,
    changeListing,
    removeListing,
    removeLegacyMock,
    removeLegacyListing,
  } = useCart()
  const navigate = useNavigate()
  const pendingFocus = useRef(null)

  const listingLoading = listingItems.length > 0 && listingStatus === 'loading'
  const listingFailed = listingItems.length > 0 && listingStatus === 'error'
  const failed = status === 'error' || listingFailed
  const loading = !failed && (status === 'loading' || listingLoading)

  useEffect(() => {
    const pending = pendingFocus.current
    if (!pending) return
    pendingFocus.current = null
    const dialog = document.getElementById('cart')
    const rows = dialog?.querySelectorAll('#cart-items li')
    if (!dialog || !rows) return
    const row = rows[pending.index] ?? rows[rows.length - 1]
    const requested = row?.querySelector(`[data-change="${pending.change}"]`)
    const fallback = row?.querySelector(
      '[data-change="-1"]:not(:disabled), [data-change="remove"]:not(:disabled)',
    )
    const target = (
      requested && !requested.disabled ? requested : fallback
    ) ?? dialog.querySelector('form button')
    target?.focus()
  })

  function handleRowClick(event) {
    const button = event.currentTarget
    const row = button.closest('li')
    const index = Array.from(row.parentElement.children).indexOf(row)
    const cartKey = row.dataset.cartKey
    const action = button.dataset.change
    pendingFocus.current = { index, change: action }
    if (!cartKey) return
    if (action === 'remove') removeListing(cartKey)
    else changeListing(cartKey, Number(action))
  }

  function handleRetry() {
    if (status === 'error') onRetry()
    if (listingItems.length > 0) retryListingItems()
  }

  const allListingOk = listingItems.length === 0 || (
    listingStatus === 'ready'
    && listingLines.length === listingItems.length
    && listingLines.every(line => line.status === 'ok')
  )
  const hasAnyItems = listingItems.length > 0 || legacy.length > 0
  const canContinue = !blocked
    && allListingOk
    && listingItems.length > 0

  function handleContinue() {
    if (!canContinue) return
    markCheckoutIntent()
    document.getElementById('cart')?.close()
    navigate('/checkout')
  }

  return (
    <dialog id="cart" aria-labelledby="cart-title">
      <header>
        <div className="dialog-title">
          <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
            <path d="M2 4h3l2.4 11h11.3L21 7H6" />
            <circle cx="9" cy="19" r="1.2" />
            <circle cx="18" cy="19" r="1.2" />
          </svg>
          <h2 id="cart-title">Seu carrinho</h2>
        </div>
        <form method="dialog"><button autoFocus>Fechar</button></form>
      </header>
      {loading && (
        <p className="cart-status" role="status">Carregando detalhes do carrinho…</p>
      )}
      {failed && (
        <p className="cart-status" role="alert">Não foi possível carregar os detalhes do carrinho.{' '}<button type="button" onClick={handleRetry}>Tentar de novo</button></p>
      )}
      {!loading && !failed && (
        <>
          <p id="cart-empty" hidden={hasAnyItems}>Seu carrinho está vazio.</p>
          <ul id="cart-items">
            {listingLines.map(line => {
              const optionLabels = Array.isArray(line.optionLabels) ? line.optionLabels : []
              const lineLabel = [
                line.name,
                line.detail,
                ...optionLabels,
              ].filter(Boolean).join(', ')
              const detailText = [
                line.detail,
                line.unitPrice
                  ? `${formatBRL(line.unitPrice)} ${line.kind === 'kit' ? 'pelo kit' : 'por unidade'}`
                  : null,
              ].filter(Boolean).join(' · ')
              const plusDisabled = line.status !== 'ok'
                || (line.purchaseLimit !== null
                  && line.purchaseLimit !== undefined
                  && line.quantity >= line.purchaseLimit)
                || line.quantity >= MAX_LINE_QUANTITY
              return (
                <li key={line.key} data-cart-key={line.key} className="cart-line">
                  <CartThumbnail src={line.image} />
                  <div className="cart-line-body">
                    <strong className="cart-name">{line.name}</strong>
                    {detailText && <small className="cart-detail">{detailText}</small>}
                    {optionLabels.length > 0 && (
                      <small className="cart-detail cart-options">
                        {optionLabels.join(' · ')}
                      </small>
                    )}
                    {line.status === 'unavailable' && (
                      <p className="cart-line-alert" role="alert">
                        {cartLineUnavailableMessage(line)}
                      </p>
                    )}
                    <div className="cart-controls">
                      <button type="button" data-change="-1" aria-label={`Diminuir quantidade — ${lineLabel}`} onClick={handleRowClick}>−</button>
                      <span>{line.quantity}</span>
                      <button type="button" data-change="1" aria-label={`Aumentar quantidade — ${lineLabel}`} onClick={handleRowClick} disabled={plusDisabled}>+</button>
                      <button type="button" data-change="remove" aria-label={`Remover — ${lineLabel}`} onClick={handleRowClick}>Remover</button>
                    </div>
                    {line.unitTotalCents !== null && (
                      <small className="cart-line-total">{formatCents(line.unitTotalCents)}</small>
                    )}
                  </div>
                </li>
              )
            })}
          </ul>
          {legacy.length > 0 && (
            <div className="cart-legacy" role="alert">
              <strong>Itens de um catálogo anterior</strong>
              <p>
                Eles foram mantidos no seu carrinho, mas não podem ser cotados
                nem comprados na versão nova. Remova-os ou recrie o item pelo
                anúncio atual para adicionar uma linha nova.
              </p>
              <ul>
                {legacyMockItems.map(item => (
                  <li key={`mock:${item.slug}`} data-legacy-product={item.slug}>
                    <span>
                      Item antigo
                      {item.product?.name ? ` (${item.product.name})` : ''}{' '}
                      <code>{item.slug}</code> · {item.quantity} un.
                      {' '}Um anúncio novo com o mesmo identificador não é este item.
                    </span>
                    <Link
                      to={`/produto/${encodeURIComponent(item.slug)}`}
                      onClick={() => removeLegacyMock(item.slug)}
                    >
                      Recriar na versão nova
                    </Link>
                    {' '}
                    <button type="button" onClick={() => removeLegacyMock(item.slug)}>
                      Remover
                    </button>
                  </li>
                ))}
                {legacyListingItems.map(item => (
                  <li key={item.key} data-legacy-listing={item.key}>
                    <span>
                      Anúncio antigo <code>{item.slug}</code> · {item.quantity} un.
                      {' '}Um anúncio novo com o mesmo identificador não é este item.
                    </span>
                    <Link
                      to={`/produto/${encodeURIComponent(item.slug)}`}
                      onClick={() => removeLegacyListing(item.key)}
                    >
                      Recriar na versão nova
                    </Link>
                    {' '}
                    <button type="button" onClick={() => removeLegacyListing(item.key)}>
                      Remover
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="cart-total">Subtotal ilustrativo <strong id="cart-total">{formatCents(subtotalCents)}</strong></p>
          {hasAnyItems && (
            <div className="cart-actions">
              <button
                className="account-submit"
                type="button"
                onClick={handleContinue}
                disabled={!canContinue}
              >
                Continuar compra
              </button>
            </div>
          )}
        </>
      )}
    </dialog>
  )
}
