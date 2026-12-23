import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useCart } from '../lib/CartContext.jsx'
import { formatBRL } from '../lib/cart.js'

/**
 * @param {{ product: import('../data/mock-products.js').Product & { listing?: boolean, soldOut?: boolean, discountPercent?: string|null }, position?: 'center'|'right'|'left'|'right-far'|'left-far'|'back', inert?: boolean, collectionSlug?: string, onSelect?: () => void }} props
 */
export default function ProductCard({ product, position, inert, collectionSlug, onSelect }) {
  const { add } = useCart()
  const isListing = Boolean(product.listing)
  const isKit = product.kind === 'kit'
  const [loadedSrc, setLoadedSrc] = useState(null)
  const [failedSrc, setFailedSrc] = useState(null)
  const src = product.image ?? null
  const loaded = Boolean(src) && loadedSrc === src
  const failed = Boolean(src) && failedSrc === src
  const hasDiscount = Boolean(
    product.basePrice
    && product.discountPercent
    && product.basePrice !== product.price,
  )
  const showFromPrice = isListing
    && !isKit
    && Number(product.variantCount) > 1
  const detailState = collectionSlug
    ? { catalogHit: { slug: collectionSlug, productSlug: product.slug } }
    : undefined

  function handleSelect(event) {
    event.preventDefault()
    event.stopPropagation()
    onSelect()
  }

  return (
    <article
      className={
        isListing
          ? `card card--listing${isKit ? ' card--kit' : ''}`
          : 'card'
      }
      data-position={position}
      inert={inert}
      onClickCapture={onSelect ? handleSelect : undefined}
    >
      {src && !failed ? (
        <div className="card-media">
          {!loaded && (
            <span className="card-media__loading" aria-hidden="true" />
          )}
          <img
            loading="lazy"
            src={src}
            alt=""
            width="760"
            height="760"
            onLoad={() => setLoadedSrc(src)}
            onError={() => setFailedSrc(src)}
          />
        </div>
      ) : (
        <div className="card-media card-media--empty" aria-hidden="true">
          Sem foto
        </div>
      )}
      <div className="product-info">
        <small>{product.detail}</small>
        <h3>
          {isListing ? (
            <Link to={`/produto/${product.slug}`} state={detailState}>
              {product.name}
            </Link>
          ) : product.name}
        </h3>
        {isKit && Array.isArray(product.items) && (
          <ul className="kit-card-items" aria-label="Componentes do kit">
            {product.items.map((item, index) => (
              <li key={`${item.product.id}-${item.variant.id}-${index}`}>
                {item.quantity}× {item.product.name}
                {item.variant.label ? ` — ${item.variant.label}` : ''}
              </li>
            ))}
          </ul>
        )}
        <div className="product-action">
          <div className="product-pricing">
            <div className="product-price-line">
              {showFromPrice && (
                <span className="product-price-from">A partir de</span>
              )}
              {hasDiscount && (
                <span
                  className="product-base-price"
                  title={
                    isKit
                      ? 'Soma dos preços normais dos produtos individuais'
                      : 'Preço base'
                  }
                >
                  {formatBRL(product.basePrice)}
                </span>
              )}
              <strong
                className={
                  hasDiscount
                    ? 'product-price product-price--highlight'
                    : 'product-price'
                }
              >
                {product.price ? formatBRL(product.price) : 'Preço indisponível'}
              </strong>
              {product.discountPercent && (
                <span className="product-discount">
                  -{product.discountPercent}%
                </span>
              )}
            </div>
          </div>
          {isListing ? (
            <>
              {product.unavailableReason === 'shipping_profile_missing' ? (
                <span className="product-unavailable">
                  Indisponível para entrega
                </span>
              ) : product.soldOut && (
                <span className="product-soldout">Esgotado</span>
              )}
              {(!product.soldOut || isKit) && (
                <Link
                  className="product-more"
                  to={`/produto/${product.slug}`}
                  state={detailState}
                >
                  Ver opções
                </Link>
              )}
            </>
          ) : (
            <button
              type="button"
              data-product={product.slug}
              aria-label={`Adicionar ao carrinho — ${product.name}, ${product.detail}`}
              onClick={() => add(product)}
            >+ carrinho</button>
          )}
        </div>
      </div>
    </article>
  )
}
