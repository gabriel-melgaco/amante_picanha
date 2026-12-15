import { useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { formatBRL, formatCents } from '../lib/cart.js'
import { useCart } from '../lib/CartContext.jsx'
import { markPrecheckoutIntent } from '../lib/precheckoutIntent.js'

/**
 * @param {{ status: 'loading'|'success'|'error', onRetry: () => void }} props
 */
export default function CartDialog({ status, onRetry }) {
  const {
    purchasable,
    legacy,
    blocked,
    subtotalCents,
    change,
    remove,
  } = useCart()
  const navigate = useNavigate()
  const pendingFocus = useRef(null)

  const entries = purchasable.map(item => [item.slug, item.count])

  useEffect(() => {
    const pending = pendingFocus.current
    if (!pending) return
    pendingFocus.current = null
    const dialog = document.getElementById('cart')
    const rows = dialog?.querySelectorAll('#cart-items li')
    if (!dialog || !rows) return
    const row = rows[pending.index] ?? rows[rows.length - 1]
    const target = row?.querySelector(`[data-change="${pending.change}"]`) ?? dialog.querySelector('form button')
    target?.focus()
  })

  function handleRowClick(event) {
    const button = event.currentTarget
    const row = button.closest('li')
    const index = Array.from(row.parentElement.children).indexOf(row)
    const slug = row.dataset.product
    const action = button.dataset.change
    pendingFocus.current = { index, change: action }
    if (action === 'remove') remove(slug)
    else change(slug, Number(action))
  }

  function handleContinue() {
    if (blocked || purchasable.length === 0) return
    markPrecheckoutIntent()
    document.getElementById('cart')?.close()
    navigate('/pre-checkout')
  }

  const canContinue = !blocked && purchasable.length > 0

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
      {status === 'loading' && (
        <p className="cart-status">Carregando detalhes do carrinho…</p>
      )}
      {status === 'error' && (
        <p className="cart-status">Não foi possível carregar os detalhes do carrinho.{' '}<button type="button" onClick={onRetry}>Tentar de novo</button></p>
      )}
      {status === 'success' && (
        <>
          <p id="cart-empty" hidden={entries.length > 0 || legacy.length > 0}>Seu carrinho está vazio.</p>
          <ul id="cart-items">
            {purchasable.map(({ slug, count, product }) => (
              <li key={slug} data-product={slug}>
                <strong className="cart-name">{product.name}</strong>
                <small className="cart-detail">{product.detail} · {formatBRL(product.price)} por unidade</small>
                <div className="cart-controls">
                  <button type="button" data-change="-1" aria-label={`Diminuir quantidade — ${product.name}, ${product.detail}`} onClick={handleRowClick}>−</button>
                  <span>{count}</span>
                  <button type="button" data-change="1" aria-label={`Aumentar quantidade — ${product.name}, ${product.detail}`} onClick={handleRowClick}>+</button>
                  <button type="button" data-change="remove" aria-label={`Remover — ${product.name}, ${product.detail}`} onClick={handleRowClick}>Remover</button>
                </div>
              </li>
            ))}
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
          {(entries.length > 0 || legacy.length > 0) && (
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
