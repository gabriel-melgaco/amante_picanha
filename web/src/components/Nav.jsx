import logo from '../../../assets/logo.png'
import { useCart } from '../lib/CartContext.jsx'

export default function Nav() {
  const { units } = useCart()

  return (
    <nav><a className="logo" href="#"><img src={logo} alt="Amante da Picanha — início" width="744" height="272" /></a><span className="links"><a href="#facas">Facas</a><a href="#tabuas">Tábuas</a><a href="#diversos">Diversos</a>
      <button id="cart-open" type="button" aria-label={`Abrir carrinho, ${units} ${units === 1 ? 'item' : 'itens'}`} aria-haspopup="dialog" aria-controls="cart" onClick={() => document.getElementById('cart')?.showModal()}>
        <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
          <path d="M2 4h3l2.4 11h11.3L21 7H6" /><circle cx="9" cy="19" r="1.2" /><circle cx="18" cy="19" r="1.2" />
        </svg><span id="cart-count" aria-live="polite">{units}</span>
      </button></span></nav>
  )
}
