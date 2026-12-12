export default function AccountLayout({ title, intro, children, footer, wide = false }) {
  return (
    <main className="account-page">
      <section
        className={wide ? 'account-card account-card--wide' : 'account-card'}
        aria-labelledby="account-title"
      >
        <header className="account-header">
          <p className="eyebrow">Amante Picanha</p>
          <h1 id="account-title" tabIndex={-1}>{title}</h1>
          {intro && <p className="account-intro">{intro}</p>}
        </header>
        {children}
        {footer && <footer className="account-footer">{footer}</footer>}
      </section>
    </main>
  )
}
