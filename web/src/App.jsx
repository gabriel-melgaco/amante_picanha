import SvgDefs from './components/SvgDefs.jsx'
import Backdrop from './components/Backdrop.jsx'
import KnifeScene from './components/KnifeScene.jsx'
import Nav from './components/Nav.jsx'
import Socials from './components/Socials.jsx'
import Chapters from './components/Chapters.jsx'
import CartDialog from './components/CartDialog.jsx'
import Catalog from './components/Catalog.jsx'
import { CartProvider } from './lib/CartContext.jsx'
import { useProducts } from './hooks/useProducts.js'

export default function App() {
  const { products, status, retry } = useProducts()

  return (
    <CartProvider products={products} productsLoaded={status === 'success'}>
      <SvgDefs />
      <Backdrop />
      <KnifeScene />
      <Nav />
      <Socials />
      <Chapters />
      <CartDialog status={status} onRetry={retry} />
      <main id="story" />
      <Catalog products={products} status={status} retry={retry} />
    </CartProvider>
  )
}
