import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useCart } from '../lib/CartContext.jsx'
import { formatBRL } from '../lib/cart.js'

/**
 * @param {{ product: import('../data/mock-products.js').Product & { listing?: boolean, soldOut?: boolean, discountPercent?: string|null }, position?: 'center'|'right'|'left'|'back', inert?: boolean, collectionSlug?: string, onSelect?: () => void }} props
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
          <strong>
            {product.price ? formatBRL(product.price) : 'Preço indisponível'}
          </strong>
          {product.discountPercent && (
            <span className="product-discount">-{product.discountPercent}%</span>
          )}
          {isListing ? (
            <>
              {product.soldOut && (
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
