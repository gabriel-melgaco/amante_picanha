import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import logo from '../../../assets/logo.png'

function OverviewIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 10.5 12 4l8 6.5V20H4z" />
      <path d="M9.5 20v-5h5v5" />
    </svg>
  )
}

function CategoriesIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 5h7v6H4zM13 5h7v3h-7zM13 10h7v9h-7zM4 13h7v6H4z" />
    </svg>
  )
}

function ProductsIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <path d="m12 3 8 4.5v9L12 21l-8-4.5v-9z" />
      <path d="m4 7.5 8 4.5 8-4.5M12 12v9" />
    </svg>
  )
}

function ListingsIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 5h16v4H4zM4 12h16v7H4z" />
      <path d="M8 16h5" />
    </svg>
  )
}

function HomeContentIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <path d="M6 3h9l3 3v15H6z" />
      <path d="M9 10h6M9 14h6M9 18h4" />
    </svg>
  )
}

function OperationsIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <path d="M8 4h8v3H8z" />
      <path d="M6 6h2v2h8V6h2v14H6z" />
      <path d="M9 11h6M9 15h4" />
    </svg>
  )
}

function OrdersIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z" />
      <path d="M9 8h6M9 12h6" />
    </svg>
  )
}

function PaymentsIcon() {
  return (
    <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="M3 10h18M7 15h4" />
    </svg>
  )
}

function MenuIcon() {
  return (
    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
      <path d="M4 7h16M4 12h16M4 17h16" />
    </svg>
  )
}

function CloseIcon() {
  return (
    <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
      <path d="m6 6 12 12M18 6 6 18" />
    </svg>
  )
}

export default function AdminLayout({ user, section, children }) {
  const [menuOpen, setMenuOpen] = useState(false)
  const { pathname } = useLocation()

  useEffect(() => {
    setMenuOpen(false)
  }, [pathname])

  useEffect(() => {
    if (!menuOpen) return undefined
    function handleKeyDown(event) {
      if (event.key === 'Escape') setMenuOpen(false)
    }
    document.addEventListener('keydown', handleKeyDown)
    document.body.classList.add('admin-menu-open')
    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      document.body.classList.remove('admin-menu-open')
    }
  }, [menuOpen])

  return (
    <div className="admin-shell">
      <header className="admin-mobile-header">
        <img
          className="admin-logo admin-logo--mobile"
          src={logo}
          alt="Amante da Picanha"
          width="744"
          height="272"
        />
        <span>Administração</span>
        <button
          type="button"
          className="admin-menu-button"
          aria-label={menuOpen ? 'Fechar menu' : 'Abrir menu'}
          aria-controls="admin-sidebar"
          aria-expanded={menuOpen}
          onClick={() => setMenuOpen(value => !value)}
        >
          {menuOpen ? <CloseIcon /> : <MenuIcon />}
        </button>
      </header>

      <div className={menuOpen ? 'admin-layout is-menu-open' : 'admin-layout'}>
        <div
          className="admin-overlay"
          aria-hidden="true"
          onClick={() => setMenuOpen(false)}
        />
        <aside
          className="admin-sidebar"
          id="admin-sidebar"
          aria-label="Menu administrativo"
        >
          <div className="admin-brand">
            <img
              className="admin-logo"
              src={logo}
              alt="Amante da Picanha"
              width="744"
              height="272"
            />
            <h1>Administração</h1>
            <span>Painel de catálogo</span>
          </div>
          <nav className="admin-nav" aria-label="Seções administrativas">
            <p className="admin-nav-label">Catálogo</p>
            <Link
              to="/management"
              aria-current={section === 'overview' ? 'page' : undefined}
              onClick={() => setMenuOpen(false)}
            >
              <OverviewIcon />
              Visão geral
            </Link>
            <Link
              to="/management/categories"
              aria-current={section === 'categories' ? 'page' : undefined}
              onClick={() => setMenuOpen(false)}
            >
              <CategoriesIcon />
              Categorias
            </Link>
            <Link
              to="/management/products"
              aria-current={section === 'products' ? 'page' : undefined}
              onClick={() => setMenuOpen(false)}
            >
              <ProductsIcon />
              Produtos
            </Link>
            <Link
              to="/management/listings"
              aria-current={section === 'listings' ? 'page' : undefined}
              onClick={() => setMenuOpen(false)}
            >
              <ListingsIcon />
              Anúncios
            </Link>
            <Link
              to="/management/home"
              aria-current={section === 'home' ? 'page' : undefined}
              onClick={() => setMenuOpen(false)}
            >
              <HomeContentIcon />
              Página inicial
            </Link>
            <p className="admin-nav-label">Operação</p>
            <Link
              to="/management/clients"
              aria-current={section === 'clients' ? 'page' : undefined}
              onClick={() => setMenuOpen(false)}
            >
              <OperationsIcon />
              Clientes
            </Link>
            <Link
              to="/management/shipping"
              aria-current={section === 'shipping' ? 'page' : undefined}
              onClick={() => setMenuOpen(false)}
            >
              <OperationsIcon />
              Frete
            </Link>
            <Link
              to="/management/orders"
              aria-current={section === 'orders' ? 'page' : undefined}
              onClick={() => setMenuOpen(false)}
            >
              <OrdersIcon />
              Pedidos
            </Link>
            <Link
              to="/management/payments"
              aria-current={section === 'payments' ? 'page' : undefined}
              onClick={() => setMenuOpen(false)}
            >
              <PaymentsIcon />
              Pagamentos
            </Link>
          </nav>
          <div className="admin-sidebar-footer">
            <div className="admin-user">
              <strong>{user?.display_name}</strong>
              {user?.display_name !== user?.email && <span>{user?.email}</span>}
            </div>
            <Link to="/account" onClick={() => setMenuOpen(false)}>
              Minha conta
            </Link>
            <Link to="/" onClick={() => setMenuOpen(false)}>
              Voltar ao catálogo
            </Link>
          </div>
        </aside>
        <main className="admin-main" inert={menuOpen ? true : undefined}>
          {children}
        </main>
      </div>
    </div>
  )
}
