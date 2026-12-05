import { useCart } from '../lib/CartContext.jsx'
import { formatBRL } from '../lib/cart.js'

/**
 * @param {{ product: import('../data/mock-products.js').Product, position?: 'center'|'right'|'left'|'back', inert?: boolean }} props
 */
export default function ProductCard({ product, position, inert }) {
  const { add } = useCart()

  return (
    <article className="card" data-position={position} inert={inert}>
      <img loading="lazy" src={product.image} alt="" width="760" height="760" />
      <div className="product-info">
        <small>{product.detail}</small>
        <h3>{product.name}</h3>
        <div className="product-action">
          <strong>{formatBRL(product.price)}</strong>
          <button
            type="button"
            data-product={product.slug}
            aria-label={`Adicionar ao carrinho — ${product.name}, ${product.detail}`}
            onClick={() => add(product)}
          >+ carrinho</button>
        </div>
      </div>
    </article>
  )
}
