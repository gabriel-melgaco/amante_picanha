import { useEffect, useState } from 'react'
import { useAuth } from '../auth/useAuth.js'
import { fetchManagedClients } from '../api/managementClients.js'
import AuthAlert from '../components/AuthAlert.jsx'

function formatDate(value) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '—' : date.toLocaleDateString('pt-BR')
}

export default function ManagementClients() {
  const { refresh } = useAuth()
  const [page, setPage] = useState(1)
  const [attempt, setAttempt] = useState(0)
  const [list, setList] = useState({ phase: 'loading', results: [] })

  useEffect(() => {
    const controller = new AbortController()
    setList({ phase: 'loading', results: [] })
    fetchManagedClients({ page, signal: controller.signal }).then(result => {
      if (controller.signal.aborted) return
      if (result.kind === 'anonymous') refresh({ quiet: true })
      setList(result.kind === 'ok'
        ? { phase: 'ready', ...result }
        : { phase: 'error', results: [] })
    }, () => {
      if (!controller.signal.aborted) setList({ phase: 'error', results: [] })
    })
    return () => controller.abort()
  }, [page, attempt, refresh])

  return (
    <section className="account-section admin-clients" aria-labelledby="clients-admin-title">
      <div className="account-toolbar">
        <h2 id="clients-admin-title">Clientes</h2>
      </div>
      <p className="account-pending">Contas cadastradas e dados comerciais confirmados.</p>

      {list.phase === 'loading' && (
        <p className="account-pending" role="status">Carregando clientes…</p>
      )}
      {list.phase === 'error' && (
        <AuthAlert tone="error" autoFocus>
          Não foi possível carregar os clientes.{' '}
          <button className="account-inline" type="button" onClick={() => setAttempt(value => value + 1)}>
            Tentar novamente
          </button>
        </AuthAlert>
      )}
      {list.phase === 'ready' && list.results.length === 0 && (
        <p className="account-pending">Nenhum cliente encontrado.</p>
      )}
      {list.phase === 'ready' && list.results.length > 0 && (
        <ul className="orders-list admin-clients-list">
          {list.results.map(client => (
            <li key={client.id} className="order-card admin-client-card">
              <div>
                <h3>{client.profile?.name || client.email}</h3>
                {client.profile && <p className="order-card-meta">{client.email}</p>}
                {client.profile?.trade_name && <p>Nome fantasia: {client.profile.trade_name}</p>}
                {client.profile?.responsible_name && <p>Responsável: {client.profile.responsible_name}</p>}
              </div>
              <div>
                <span className="order-admin-card__label">Cadastro</span>
                <p>{client.profile ? (client.profile.person_type === 'PF' ? 'Pessoa física' : 'Pessoa jurídica') : 'Dados não confirmados'}</p>
                {client.profile && <p>Documento: {client.profile.document_masked}</p>}
              </div>
              <div>
                <span className="order-admin-card__label">Contato</span>
                <p>{client.profile?.phone || 'Telefone não informado'}</p>
              </div>
              <div>
                <span className="order-admin-card__label">Conta</span>
                <p>{client.is_active ? 'Ativa' : 'Inativa'}</p>
                <p>Desde {formatDate(client.date_joined)}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
      {list.phase === 'ready' && list.pages > 1 && (
        <div className="orders-pagination" role="navigation" aria-label="Paginação de clientes">
          <button className="account-secondary" type="button" disabled={page <= 1} onClick={() => setPage(value => value - 1)}>
            Anterior
          </button>
          <span>Página {page} de {list.pages} · {list.count} cliente(s)</span>
          <button className="account-secondary" type="button" disabled={page >= list.pages} onClick={() => setPage(value => value + 1)}>
            Próxima
          </button>
        </div>
      )}
    </section>
  )
}
