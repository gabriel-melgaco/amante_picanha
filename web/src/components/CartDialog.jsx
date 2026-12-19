import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { cartLineUnavailableMessage, formatBRL, formatCents } from '../lib/cart.js'
import { useCart } from '../lib/CartContext.jsx'
import { markCheckoutIntent } from '../lib/checkoutIntent.js'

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

/**
 * @param {{ status: 'loading'|'success'|'error', onRetry: () => void }} props
 */
export default function CartDialog({ status, onRetry }) {
  const {
    purchasable,
    legacy,
    blocked,
    subtotalCents,
    listingItems,
    listingLines,
    listingStatus,
    retryListingItems,
    change,
    remove,
    changeListing,
    removeListing,
  } = useCart()
  const navigate = useNavigate()
  const pendingFocus = useRef(null)

  const entries = purchasable.map(item => [item.slug, item.count])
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
    const slug = row.dataset.product
    const action = button.dataset.change
    pendingFocus.current = { index, change: action }
    if (cartKey) {
      if (action === 'remove') removeListing(cartKey)
      else changeListing(cartKey, Number(action))
      return
    }
    if (action === 'remove') remove(slug)
    else change(slug, Number(action))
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
  const canContinue = !blocked
    && allListingOk
    && (entries.length > 0 || listingItems.length > 0)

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
          <p id="cart-empty" hidden={entries.length > 0 || legacy.length > 0 || listingItems.length > 0}>Seu carrinho está vazio.</p>
          <ul id="cart-items">
            {purchasable.map(({ slug, count, product }) => (
              <li key={slug} data-product={slug} className="cart-line">
                <CartThumbnail src={product.image} />
                <div className="cart-line-body">
                  <strong className="cart-name">{product.name}</strong>
                  <small className="cart-detail">{product.detail} · {formatBRL(product.price)} por unidade</small>
                  <div className="cart-controls">
                    <button type="button" data-change="-1" aria-label={`Diminuir quantidade — ${product.name}, ${product.detail}`} onClick={handleRowClick}>−</button>
                    <span>{count}</span>
                    <button type="button" data-change="1" aria-label={`Aumentar quantidade — ${product.name}, ${product.detail}`} onClick={handleRowClick}>+</button>
                    <button type="button" data-change="remove" aria-label={`Remover — ${product.name}, ${product.detail}`} onClick={handleRowClick}>Remover</button>
                  </div>
                </div>
              </li>
            ))}
            {listingLines.map(line => {
              const lineLabel = line.detail ? `${line.name}, ${line.detail}` : line.name
              const detailText = [
                line.detail,
                line.unitPrice ? `${formatBRL(line.unitPrice)} por unidade` : null,
              ].filter(Boolean).join(' · ')
              const plusDisabled = line.status !== 'ok'
                || (line.purchaseLimit !== null && line.quantity >= line.purchaseLimit)
              return (
                <li key={line.key} data-cart-key={line.key} className="cart-line">
                  <CartThumbnail src={line.image} />
                  <div className="cart-line-body">
                    <strong className="cart-name">{line.name}</strong>
                    {detailText && <small className="cart-detail">{detailText}</small>}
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
                Eles foram mantidos no seu carrinho, mas não podem ser comprados
                na vitrine atual nem enviados ao checkout até a migração.
                {blocked ? ' Remova-os para continuar.' : ''}
              </p>
              <ul>
                {legacy.map(item => (
                  <li key={item.slug} data-legacy-product={item.slug}>
                    <span>
                      Item antigo <code>{item.slug}</code> · {item.count} un.
                      {item.collision
                        ? ' · há um anúncio com o mesmo identificador, mas ele não é este item.'
                        : ''}
                    </span>
                    <button type="button" onClick={() => remove(item.slug)}>
                      Remover
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <p className="cart-total">Subtotal ilustrativo <strong id="cart-total">{formatCents(subtotalCents)}</strong></p>
          {(entries.length > 0 || legacy.length > 0 || listingItems.length > 0) && (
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
