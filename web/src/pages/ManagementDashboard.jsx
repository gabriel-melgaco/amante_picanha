import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'
import { fetchManagementDashboard } from '../api/dashboard.js'
import { formatBRL, formatCents, priceCents } from '../lib/cart.js'
import { SHIPPING_PROGRESS_LABELS } from '../lib/shippingProgress.js'
import { adminErrorMessage } from '../components/managementMessages.js'
import AuthAlert from '../components/AuthAlert.jsx'

const PERIOD_OPTIONS = [
  ['today', 'Hoje'],
  ['7d', 'Últimos 7 dias'],
  ['30d', 'Últimos 30 dias'],
  ['custom', 'Personalizado'],
]

const ORDER_STATUS_OPTIONS = [
  ['awaiting_payment', 'Aguardando pagamento'],
  ['paid', 'Pago'],
  ['cancelled', 'Cancelado'],
  ['expired', 'Expirado'],
]

const SHIPPING_STAGE_ORDER = [
  'not_started',
  'cart',
  'purchased',
  'label_generated',
  'partially_posted',
  'posted',
  'delivered',
  'attention',
  'review',
]

const numberFormat = new Intl.NumberFormat('pt-BR')

function formatNumber(value) {
  return numberFormat.format(value)
}

function formatDate(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return '—'
  }
  const [year, month, day] = value.split('-')
  return `${day}/${month}/${year}`
}

function formatDateTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('pt-BR', {
    dateStyle: 'short',
    timeStyle: 'short',
  })
}

function dashboardErrorMessage(error) {
  if (!error) return 'Não foi possível carregar a visão geral.'
  if (error.kind === 'invalid_response') {
    return 'O servidor retornou dados inválidos para a visão geral.'
  }
  if (error.kind === 'network' || error.kind === 'timeout') {
    return 'Não foi possível conectar ao serviço do painel.'
  }
  if (error.kind === 'server') {
    return 'O painel está indisponível no momento. Tente novamente.'
  }
  if (error.kind === 'validation') {
    const first = Object.values(error.fields || {})[0]
    return first?.join(' ') || 'Revise as datas do intervalo.'
  }
  return adminErrorMessage(error.kind)
}

function DailyChart({
  title,
  subtitle,
  ariaLabel,
  rows,
  lines,
  formatValue,
}) {
  const max = Math.max(
    1,
    ...rows.flatMap(row => lines.map(line => Number(row[line.key]) || 0)),
  )
  const hasData = rows.some(row => (
    lines.some(line => (Number(row[line.key]) || 0) > 0)
  ))
  const width = 640
  const height = 190
  const padLeft = 36
  const padRight = 12
  const padTop = 16
  const padBottom = 34
  const plotWidth = width - padLeft - padRight
  const plotHeight = height - padTop - padBottom
  const groupWidth = plotWidth / Math.max(rows.length, 1)
  const barWidth = Math.max(
    2,
    Math.min(18, (groupWidth - 6) / Math.max(lines.length, 1)),
  )
  const labelEvery = Math.max(1, Math.ceil(rows.length / 6))

  return (
    <figure className="dashboard-chart">
      <figcaption>
        <strong>{title}</strong>
        <span>{subtitle}</span>
      </figcaption>
      <div className="dashboard-chart-legend" aria-hidden="true">
        {lines.map(line => (
          <span key={line.key} className={`dashboard-chart-key dashboard-chart-key--${line.tone}`}>
            <i /> {line.label}
          </span>
        ))}
      </div>
      {!hasData ? (
        <p className="dashboard-zero" role="status">Sem dados no período.</p>
      ) : (
        <svg
          className="dashboard-chart-svg"
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label={ariaLabel}
        >
          <desc>{ariaLabel}</desc>
          <line
            x1={padLeft}
            y1={padTop + plotHeight}
            x2={width - padRight}
            y2={padTop + plotHeight}
            className="dashboard-chart-axis"
          />
          {rows.map((row, rowIndex) => {
            const groupX = padLeft + rowIndex * groupWidth
            const showLabel = (
              rowIndex === 0
              || rowIndex === rows.length - 1
              || rowIndex % labelEvery === 0
            )
            return (
              <g key={row.date}>
                {lines.map((line, lineIndex) => {
                  const value = Number(row[line.key]) || 0
                  const barHeight = (value / max) * plotHeight
                  const x = (
                    groupX
                    + (groupWidth - barWidth * lines.length) / 2
                    + lineIndex * barWidth
                  )
                  const y = padTop + plotHeight - barHeight
                  return (
                    <rect
                      key={line.key}
                      x={x}
                      y={y}
                      width={Math.max(1, barWidth - 1)}
                      height={Math.max(0, barHeight)}
                      className={`dashboard-chart-bar dashboard-chart-bar--${line.tone}`}
                      data-date={row.date}
                    >
                      <title>
                        {`${formatDate(row.date)} — ${line.label}: ${formatValue(value, line)}`}
                      </title>
                    </rect>
                  )
                })}
                {showLabel && (
                  <text
                    x={groupX + groupWidth / 2}
                    y={height - 10}
                    textAnchor="middle"
                    className="dashboard-chart-label"
                  >
                    {formatDate(row.date).slice(0, 5)}
                  </text>
                )}
              </g>
            )
          })}
        </svg>
      )}
      <details className="dashboard-chart-data">
        <summary>Ver dados por dia</summary>
        <div className="dashboard-chart-table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Dia</th>
                {lines.map(line => <th key={line.key} scope="col">{line.label}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.map(row => (
                <tr key={row.date}>
                  <th scope="row">{formatDate(row.date)}</th>
                  {lines.map(line => (
                    <td key={line.key}>{formatValue(Number(row[line.key]) || 0, line)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  )
}

function DashboardSkeleton() {
  return (
    <div className="dashboard-skeleton" role="status" aria-live="polite">
      <p className="account-pending">Carregando visão geral…</p>
      <div className="dashboard-skeleton-grid" aria-hidden="true">
        {Array.from({ length: 6 }, (_, index) => (
          <div key={index} className="dashboard-skeleton-card" />
        ))}
      </div>
    </div>
  )
}

export default function ManagementDashboard() {
  const { refresh } = useAuth()
  const fromId = useId()
  const toId = useId()
  const [active, setActive] = useState({
    period: '7d',
    from: '',
    to: '',
  })
  const [customMode, setCustomMode] = useState(false)
  const [customFrom, setCustomFrom] = useState('')
  const [customTo, setCustomTo] = useState('')
  const [customError, setCustomError] = useState('')
  const [reloadKey, setReloadKey] = useState(0)
  const [state, setState] = useState({
    phase: 'loading',
    dashboard: null,
    error: null,
  })
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    fetchManagementDashboard({
      period: active.period,
      from: active.from,
      to: active.to,
      signal: controller.signal,
    }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        if (result.kind === 'aborted') return
        if (result.kind === 'ok') {
          setState({ phase: 'ready', dashboard: result.dashboard, error: null })
          return
        }
        if (result.kind === 'anonymous') refresh({ quiet: true })
        setState({
          phase: 'error',
          dashboard: null,
          error: result,
        })
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setState({
          phase: 'error',
          dashboard: null,
          error: { kind: 'network' },
        })
      },
    )
    return () => controller.abort()
  }, [active, reloadKey, refresh])

  function reload() {
    setState({ phase: 'loading', dashboard: null, error: null })
    setReloadKey(value => value + 1)
  }

  function choosePeriod(period) {
    setCustomMode(false)
    setCustomError('')
    setState({ phase: 'loading', dashboard: null, error: null })
    setActive({ period, from: '', to: '' })
  }

  function applyCustom(event) {
    event.preventDefault()
    const from = customFrom.trim()
    const to = customTo.trim()
    if (!from || !to) {
      setCustomError('Informe a data inicial e a data final.')
      return
    }
    if (from > to) {
      setCustomError('A data final deve ser igual ou posterior à inicial.')
      return
    }
    setCustomError('')
    setState({ phase: 'loading', dashboard: null, error: null })
    setActive({ period: 'custom', from, to })
  }

  const dashboard = state.dashboard
  const activeButton = customMode ? 'custom' : active.period
  const periodValidation = state.phase === 'error'
    && state.error?.kind === 'validation'
    ? state.error.fields
    : null

  return (
    <section className="admin-dashboard" aria-labelledby="admin-overview-title">
      <header className="admin-dashboard-header">
        <div>
          <p className="eyebrow">Painel administrativo</p>
          <h2 id="admin-overview-title">Visão geral</h2>
          <p className="admin-dashboard-intro">
            Audiência do site, vendas confirmadas e situação operacional dos
            pedidos.
          </p>
          {dashboard?.is_sandbox && (
            <p className="dashboard-sandbox-badge">Dados de teste (sandbox)</p>
          )}
        </div>
        <button
          className="account-secondary"
          type="button"
          onClick={reload}
          disabled={state.phase === 'loading'}
        >
          Atualizar
        </button>
      </header>

      <div className="dashboard-period" role="group" aria-label="Período">
        {PERIOD_OPTIONS.map(([key, label]) => (
          <button
            key={key}
            type="button"
            className="dashboard-period-button"
            aria-pressed={activeButton === key}
            onClick={() => {
              if (key === 'custom') {
                setCustomMode(true)
                setCustomError('')
                return
              }
              choosePeriod(key)
            }}
          >
            {label}
          </button>
        ))}
      </div>

      {customMode && (
        <form className="dashboard-custom-period" onSubmit={applyCustom}>
          <div className="field">
            <label htmlFor={fromId}>Data inicial</label>
            <input
              id={fromId}
              type="date"
              value={customFrom}
              onChange={event => setCustomFrom(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor={toId}>Data final</label>
            <input
              id={toId}
              type="date"
              value={customTo}
              onChange={event => setCustomTo(event.target.value)}
            />
          </div>
          <button className="account-secondary" type="submit">Aplicar</button>
          {customError && <p className="field-error" role="alert">{customError}</p>}
          {periodValidation && (
            <p className="field-error" role="alert">
              {Object.values(periodValidation).flat().join(' ')}
            </p>
          )}
        </form>
      )}

      {state.phase === 'loading' && <DashboardSkeleton />}

      {state.phase === 'error' && state.error?.kind !== 'validation' && (
        <div className="dashboard-error">
          <AuthAlert tone="error">
            {dashboardErrorMessage(state.error)}
          </AuthAlert>
          <button
            className="account-secondary"
            type="button"
            onClick={reload}
          >
            Tentar novamente
          </button>
        </div>
      )}

      {state.phase === 'ready' && dashboard && (
        <>
          <p className="dashboard-period-summary">
            Período: <strong>{formatDate(dashboard.period.start)}</strong> a{' '}
            <strong>{formatDate(dashboard.period.end)}</strong>
            {' · '}Última atualização:{' '}
            <strong>{formatDateTime(dashboard.generated_at)}</strong>
          </p>

          <div className="dashboard-card-grid">
            <article className="dashboard-card">
              <p className="dashboard-card-label">Visitas</p>
              <strong className="dashboard-card-value">
                {formatNumber(dashboard.audience.visits)}
              </strong>
              <p className="dashboard-card-note">
                Sessões de navegação no período, no fuso America/Sao_Paulo.
              </p>
            </article>
            <article className="dashboard-card">
              <p className="dashboard-card-label">
                Visitantes únicos diários estimados
              </p>
              <strong className="dashboard-card-value">
                {formatNumber(dashboard.audience.estimated_daily_unique_sum)}
              </strong>
              <p className="dashboard-card-note">
                Soma dos únicos de cada dia (HMAC diário sem cookie). Não
                representa pessoas únicas no período inteiro.
              </p>
            </article>
            <article className="dashboard-card">
              <p className="dashboard-card-label">Pedidos pagos</p>
              <strong className="dashboard-card-value">
                {formatNumber(dashboard.sales.paid_orders)}
              </strong>
              <p className="dashboard-card-note">
                Pedidos confirmados pelo pagamento (paid_at), contados uma vez.
              </p>
            </article>
            <article className="dashboard-card">
              <p className="dashboard-card-label">Valor vendido</p>
              <strong className="dashboard-card-value">
                {formatBRL(dashboard.sales.revenue)}
              </strong>
              <p className="dashboard-card-note">
                Receita contratada dos pedidos pagos no período.
              </p>
            </article>
            <article className="dashboard-card">
              <p className="dashboard-card-label">Ticket médio</p>
              <strong className="dashboard-card-value">
                {formatBRL(dashboard.sales.average_ticket)}
              </strong>
              <p className="dashboard-card-note">
                Valor vendido dividido pelos pedidos pagos.
              </p>
            </article>
            <article className="dashboard-card">
              <p className="dashboard-card-label">
                Pedidos aguardando ação/envio
              </p>
              <strong className="dashboard-card-value">
                {formatNumber(dashboard.shipping.awaiting_action_or_shipment)}
              </strong>
              <p className="dashboard-card-note">
                Pagos ainda não enviados/entregues. Pago é diferente de
                enviado; usa o progresso de envio persistido.
              </p>
            </article>
          </div>

          {!dashboard.audience.enabled && (
            <p className="dashboard-note">
              Coleta de audiência desativada até a revisão de privacidade.
              Não há histórico anterior à ativação.
            </p>
          )}

          <section className="dashboard-section" aria-labelledby="dashboard-audience-title">
            <div className="dashboard-section-header">
              <h3 id="dashboard-audience-title">Audiência por dia</h3>
              <p>Referência: dia civil em America/Sao_Paulo.</p>
            </div>
            <DailyChart
              title="Audiência diária"
              subtitle="Visitas e únicos diários estimados (sem cookie)."
              ariaLabel="Gráfico de visitas e visitantes únicos diários estimados"
              rows={dashboard.audience.series}
              lines={[
                { key: 'visits', label: 'Visitas', tone: 'audience' },
                {
                  key: 'estimated_daily_unique',
                  label: 'Únicos diários estimados',
                  tone: 'unique',
                },
              ]}
              formatValue={value => formatNumber(value)}
            />
          </section>

          <section className="dashboard-section" aria-labelledby="dashboard-sales-title">
            <div className="dashboard-section-header">
              <h3 id="dashboard-sales-title">Vendas e financeiro comercial</h3>
              <p>
                Referência: data de confirmação do pagamento (paid_at). Não
                representam lucro, caixa líquido, taxas do gateway, despesas,
                repasses ou conciliação bancária.
              </p>
            </div>
            <dl className="dashboard-component-list">
              <div>
                <dt>Subtotal dos produtos (informativo)</dt>
                <dd>{formatBRL(dashboard.sales.product_subtotal)}</dd>
              </div>
              <div>
                <dt>Frete contratado (informativo)</dt>
                <dd>{formatBRL(dashboard.sales.contracted_shipping)}</dd>
              </div>
            </dl>
            <p className="dashboard-note">
              Subtotal e frete são componentes informativos do total
              contratado; não são somados novamente ao valor vendido.
            </p>
            {dashboard.sales.paid_orders === 0 && (
              <p className="dashboard-zero" role="status">
                Sem vendas confirmadas neste período.
              </p>
            )}
            <DailyChart
              title="Vendas diárias"
              subtitle="Valor vendido por dia de confirmação do pagamento."
              ariaLabel="Gráfico de valor vendido por dia"
              rows={dashboard.sales.series.map(row => ({
                ...row,
                revenue_cents: priceCents(row.revenue),
              }))}
              lines={[
                { key: 'revenue_cents', label: 'Valor vendido', tone: 'sales' },
              ]}
              formatValue={value => formatCents(value)}
            />
          </section>

          <section className="dashboard-section" aria-labelledby="dashboard-operations-title">
            <div className="dashboard-section-header">
              <h3 id="dashboard-operations-title">Operação e envio</h3>
              <p>
                Pedidos por situação usam a data de criação (created_at);
                envio usa a data de pagamento (paid_at) e o progresso
                persistido.
              </p>
            </div>
            <div className="dashboard-status-grid">
              {ORDER_STATUS_OPTIONS.map(([key, label]) => (
                <div
                  key={key}
                  className={`dashboard-status dashboard-status--${key}`}
                >
                  <span>{label}</span>
                  <strong>{formatNumber(dashboard.orders.statuses[key])}</strong>
                </div>
              ))}
            </div>
            <p className="dashboard-callout">
              <strong>Pago não significa enviado.</strong> Um pedido só entra
              como enviado/entregue conforme o progresso de envio persistido;
              etiqueta gerada ainda não é postagem.
            </p>
            <dl className="dashboard-shipping-stages">
              {SHIPPING_STAGE_ORDER.map(stage => (
                <div
                  key={stage}
                  className={`dashboard-shipping-stage dashboard-shipping-stage--${stage}`}
                >
                  <dt>{SHIPPING_PROGRESS_LABELS[stage]}</dt>
                  <dd>{formatNumber(dashboard.shipping.stages[stage])}</dd>
                </div>
              ))}
            </dl>
            <p className="dashboard-note">
              Postados ou entregues: {' '}
              <strong>{formatNumber(dashboard.shipping.posted_or_delivered)}</strong>
              {' '}de {formatNumber(dashboard.sales.paid_orders)} pedidos pagos
              elegíveis.
            </p>
            {dashboard.pending_classification.paid_orders > 0 && (
              <p className="dashboard-warning" role="status">
                {formatNumber(dashboard.pending_classification.paid_orders)}
                {' '}pedido(s) pago(s) pendente(s) de classificação de origem
                ({formatBRL(dashboard.pending_classification.total)}) não
                entram no faturamento.
              </p>
            )}
            {dashboard.financial_review.paid_orders > 0 && (
              <p className="dashboard-warning" role="status">
                {formatNumber(dashboard.financial_review.paid_orders)}
                {' '}pedido(s) em revisão financeira ou com inconsistência
                ({formatBRL(dashboard.financial_review.total)}) não entram no
                faturamento.
              </p>
            )}
          </section>
        </>
      )}

      <nav className="admin-dashboard-links" aria-label="Atalhos administrativos">
        <Link className="account-submit account-submit--link" to="/management/orders">
          Gerenciar pedidos
        </Link>
        <Link className="account-submit account-submit--link" to="/management/payments">
          Gerenciar pagamentos
        </Link>
        <Link className="account-submit account-submit--link" to="/management/categories">
          Gerenciar categorias
        </Link>
        <Link className="account-submit account-submit--link" to="/management/products">
          Gerenciar produtos
        </Link>
        <Link className="account-submit account-submit--link" to="/management/listings">
          Gerenciar anúncios
        </Link>
      </nav>
    </section>
  )
}
