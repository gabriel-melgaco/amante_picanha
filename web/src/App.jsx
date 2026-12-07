import { useEffect, useState } from 'react'
import SvgDefs from './components/SvgDefs.jsx'
import Backdrop from './components/Backdrop.jsx'
import KnifeScene from './components/KnifeScene.jsx'
import Loader from './components/Loader.jsx'
import Nav from './components/Nav.jsx'
import Socials from './components/Socials.jsx'
import Chapters from './components/Chapters.jsx'
import CartDialog from './components/CartDialog.jsx'
import Catalog from './components/Catalog.jsx'
import { CartProvider } from './lib/CartContext.jsx'
import { searchProducts } from './lib/search.js'
import { useProducts } from './hooks/useProducts.js'

export default function App() {
  const { products, status, retry } = useProducts()
  const [sceneReady, setSceneReady] = useState(false)
  const [loaderGone, setLoaderGone] = useState(false)
  const [search, setSearch] = useState(null)

  function handleSearch(query) {
    if (!query.trim()) return
    setSearch({ query, result: searchProducts(products, query) })
  }

  useEffect(() => {
    if (!sceneReady || loaderGone) return
    const timer = setTimeout(() => setLoaderGone(true), 300)
    return () => clearTimeout(timer)
  }, [sceneReady, loaderGone])

  return (
    <CartProvider products={products} productsLoaded={status === 'success'}>
      {!loaderGone && <Loader hiding={sceneReady} />}
      <SvgDefs />
      <Backdrop />
      <KnifeScene onReady={() => setSceneReady(true)} />
      <Nav onSearch={handleSearch} search={search} />
      <Socials />
      <Chapters />
      <CartDialog status={status} onRetry={retry} />
      <main id="story" />
      <Catalog products={products} status={status} retry={retry} searchHit={search?.result} />
    </CartProvider>
  )
}
