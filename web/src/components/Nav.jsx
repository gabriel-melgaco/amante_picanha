import { useEffect, useRef } from 'react'
import { Link } from 'react-router-dom'
import logo from '../../../assets/logo.png'
import { useAuth } from '../auth/useAuth.js'
import { useCart } from '../lib/CartContext.jsx'

function PersonIcon() {
  return (
    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="8" r="3.2" />
      <path d="M5.5 20c.8-3.4 3.2-5.2 6.5-5.2s5.7 1.8 6.5 5.2" />
    </svg>
  )
}

function HomeIcon() {
  return (
    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 10.5 12 4l8 6.5V20H4z" />
      <path d="M9.5 20v-5h5v5" />
    </svg>
  )
}

export default function Nav({
  onSearch,
  search,
  onOpenAccount,
  categories = [],
  categoriesStatus = 'success',
}) {
  const { units } = useCart()
  const { status } = useAuth()
  const authenticated = status === 'authenticated'
  const categoryLinks = categoriesStatus === 'success'
    ? categories.filter(category => category.parent_id === null)
    : []
  const cartButtonRef = useRef(null)
  const previousUnits = useRef(units)

  useEffect(() => {
    const increased = units > previousUnits.current
    previousUnits.current = units
    if (!increased) return
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches) return
    const button = cartButtonRef.current
    if (!button) return
    button.classList.remove('cart-zoom')
    void button.offsetWidth
    button.classList.add('cart-zoom')
  }, [units])

  function handleSubmit(event) {
    event.preventDefault()
    onSearch(event.currentTarget.elements.q.value)
  }

  return (
    <nav><Link className="logo" to="/"><img src={logo} alt="Amante da Picanha — início" width="744" height="272" /></Link><span className="links"><span className="nav-categories"><Link className="nav-home" to="/" aria-label="Home" onClick={() => window.scrollTo({ top: 0 })}><HomeIcon /></Link>{categoryLinks.map(category => <Link key={category.id} to={`/#${category.slug}`}>{category.name}</Link>)}</span>
      <form className="nav-search" role="search" onSubmit={handleSubmit}>
        <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" />
        </svg>
        <input name="q" type="search" aria-label="Buscar produtos" placeholder="Buscar produtos…" />
        {search && !search.result && <p role="status">Não encontramos “{search.query}”</p>}
      </form>
      <span className="nav-quick-actions">{authenticated ? (
        <button
          id="account-nav"
          type="button"
          className="nav-auth"
          aria-label="Minha conta"
          aria-haspopup="dialog"
          aria-controls="account-panel"
          onClick={onOpenAccount}
        >
          <PersonIcon />
          <span aria-hidden="true" className="nav-auth-long">Minha conta</span>
          <span aria-hidden="true" className="nav-auth-short">Conta</span>
        </button>
      ) : (
        <Link className="nav-auth" to="/account/login" aria-label="Entrar">
          <PersonIcon />
          <span aria-hidden="true" className="nav-auth-long">Entrar</span>
          <span aria-hidden="true" className="nav-auth-short">Entrar</span>
        </Link>
      )}
      <button
        ref={cartButtonRef}
        id="cart-open"
        type="button"
        aria-label={`Abrir carrinho, ${units} ${units === 1 ? 'item' : 'itens'}`}
        aria-haspopup="dialog"
        aria-controls="cart"
        onClick={() => document.getElementById('cart')?.showModal()}
        onAnimationEnd={event => event.currentTarget.classList.remove('cart-zoom')}
      >
        <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
          <path d="M2 4h3l2.4 11h11.3L21 7H6" /><circle cx="9" cy="19" r="1.2" /><circle cx="18" cy="19" r="1.2" />
        </svg><span id="cart-count" aria-live="polite">{units}</span>
      </button></span></span></nav>
  )
}
