import { useEffect, useMemo, useRef } from 'react'
import { groupProducts } from '../data/categories.js'
import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'
import Collection from './Collection.jsx'
import EditableText from './EditableText.jsx'
import Footer from './Footer.jsx'

/**
 * @param {{
 *   products: import('../data/mock-products.js').Product[],
 *   status: 'loading'|'success'|'error',
 *   retry: () => void,
 *   searchHit: { slug: string, productSlug?: string }|null,
 *   categories: Array<{ id: number, slug: string, name: string, path: string, parent_id: number|null }>,
 *   categoriesStatus: 'loading'|'success'|'error',
 *   retryCategories: () => void,
 * }} props
 */
export default function Catalog({
  products,
  status,
  retry,
  searchHit,
  categories,
  categoriesStatus,
  retryCategories,
  content = DEFAULT_HOME_CONTENT,
}) {
  const ref = useRef(null)
  const groups = useMemo(
    () => (
      categoriesStatus === 'success'
        ? groupProducts(products, categories)
        : []
    ),
    [products, categories, categoriesStatus],
  )

  useEffect(() => {
    const section = ref.current
    if (!section) return
    const observer = new IntersectionObserver(([entry]) => {
      document.body.classList.toggle('catalog-open', entry.isIntersecting)
    })
    observer.observe(section)
    return () => {
      observer.disconnect()
      document.body.classList.remove('catalog-open')
    }
  }, [])

  return (
    <section id="catalog" ref={ref} aria-label="Catálogo de produtos">
      {status === 'loading' && (
        <p className="catalog-status" role="status">Carregando produtos…</p>
      )}
      {status === 'error' && (
        <p className="catalog-status" role="alert">Não foi possível carregar os produtos.{' '}<button type="button" onClick={retry}>Tentar de novo</button></p>
      )}
      {categoriesStatus === 'loading' && (
        <p className="catalog-status" role="status">Carregando categorias…</p>
      )}
      {categoriesStatus === 'error' && (
        <p className="catalog-status" role="alert">
          Não foi possível carregar as categorias. Nenhuma categoria foi exibida.{' '}
          <button type="button" onClick={retryCategories}>Tentar de novo</button>
        </p>
      )}
      {status === 'success' && categoriesStatus === 'success' && groups.map(group => (
        <Collection
          key={group.slug}
          slug={group.slug}
          title={group.title}
          products={group.products}
          searchHit={searchHit}
          content={content}
        />
      ))}
      <aside className="custom-order" aria-labelledby="custom-order-title">
        <h2 id="custom-order-title">
          <EditableText
            field="custom_order_title"
            value={content.custom_order_title}
          />
        </h2>
        <p>
          <EditableText
            field="custom_order_body"
            value={content.custom_order_body}
          />
        </p>
        <EditableText
          as="a"
          field="custom_order_cta_label"
          related={['custom_order_url']}
          href={content.custom_order_url}
          target="_blank"
          rel="noopener noreferrer"
          value={content.custom_order_cta_label}
        />
      </aside>
      {status === 'success' && categoriesStatus === 'success' && (
        <Footer content={content} />
      )}
    </section>
  )
}
