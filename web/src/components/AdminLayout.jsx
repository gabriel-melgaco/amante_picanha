import { Link } from 'react-router-dom'

export default function AdminLayout({ user, section, children }) {
  return (
    <div className="admin-shell">
      <header className="admin-topbar">
        <div className="admin-brand">
          <p className="eyebrow">Amante Picanha</p>
          <h1>Administração</h1>
        </div>
        <nav className="admin-nav" aria-label="Seções administrativas">
          <Link
            to="/management"
            aria-current={section === 'overview' ? 'page' : undefined}
          >
            Visão geral
          </Link>
          <Link
            to="/management/categories"
            aria-current={section === 'categories' ? 'page' : undefined}
          >
            Categorias
          </Link>
        </nav>
        <div className="admin-account">
          <span className="admin-account-name">{user?.display_name}</span>
          {user?.display_name !== user?.email && (
            <span className="admin-account-email">{user?.email}</span>
          )}
          <Link to="/account">Minha conta</Link>
          <Link to="/">Voltar ao catálogo</Link>
        </div>
      </header>
      <main className="admin-main">{children}</main>
    </div>
  )
}
