import { useEffect, useMemo, useRef } from 'react'
import { groupProducts } from '../data/categories.js'
import Collection from './Collection.jsx'
import Footer from './Footer.jsx'

/**
 * @param {{ products: import('../data/mock-products.js').Product[], status: 'loading'|'success'|'error', retry: () => void }} props
 */
export default function Catalog({ products, status, retry }) {
  const ref = useRef(null)
  const groups = useMemo(() => groupProducts(products), [products])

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
      {status === 'success' && (
        <>
          {groups.map(group => <Collection key={group.slug} slug={group.slug} title={group.title} products={group.products} />)}
          <Footer />
        </>
      )}
    </section>
  )
}
