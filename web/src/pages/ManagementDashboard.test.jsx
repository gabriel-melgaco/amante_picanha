import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import ManagementDashboard from './ManagementDashboard.jsx'

let auth

vi.mock('../auth/useAuth.js', () => ({ useAuth: () => auth }))
vi.mock('../api/dashboard.js', () => ({
  fetchManagementDashboard: vi.fn(),
}))

import { fetchManagementDashboard } from '../api/dashboard.js'

const styles = readFileSync(resolve(process.cwd(), 'src/styles.css'), 'utf8')

function makeDashboard(overrides = {}) {
  const base = {
    environment: 'sandbox',
    is_sandbox: true,
    financial_scope: 'commercial_revenue',
    generated_at: '2026-12-27T15:30:00+00:00',
    timezone: 'America/Sao_Paulo',
    period: {
      key: '7d',
      start: '2026-12-21',
      end: '2026-12-27',
      days: 7,
    },
    audience: {
      enabled: true,
      visits: 1234,
      estimated_daily_unique_sum: 987,
      series: [
        '2026-12-21', '2026-12-22', '2026-12-23', '2026-12-24',
        '2026-12-25', '2026-12-26', '2026-12-27',
      ].map((date, index) => ({
        date,
        visits: index === 0 ? 1234 : 0,
        estimated_daily_unique: index === 0 ? 987 : 0,
      })),
    },
    sales: {
      reference: 'paid_at',
      paid_orders: 2,
      revenue: '1290.50',
      average_ticket: '645.25',
      product_subtotal: '1200.00',
      contracted_shipping: '90.50',
      series: [
        '2026-12-21', '2026-12-22', '2026-12-23', '2026-12-24',
        '2026-12-25', '2026-12-26', '2026-12-27',
      ].map((date, index) => ({
        date,
        paid_orders: index === 1 ? 2 : 0,
        revenue: index === 1 ? '1290.50' : '0.00',
      })),
    },
    orders: {
      reference: 'created_at',
      statuses: {
        awaiting_payment: 3,
        paid: 2,
        cancelled: 1,
        expired: 4,
      },
    },
    shipping: {
      reference: 'paid_at',
      stages: {
        not_started: 0,
        cart: 0,
        purchased: 0,
        label_generated: 1,
        partially_posted: 0,
        posted: 0,
        delivered: 0,
        attention: 0,
        review: 0,
      },
      posted_or_delivered: 0,
      awaiting_action_or_shipment: 2,
    },
    pending_classification: { paid_orders: 0, total: '0.00' },
    financial_review: { paid_orders: 0, total: '0.00' },
  }
  return {
    ...base,
    ...overrides,
    audience: { ...base.audience, ...(overrides.audience || {}) },
    sales: { ...base.sales, ...(overrides.sales || {}) },
    orders: { ...base.orders, ...(overrides.orders || {}) },
    shipping: { ...base.shipping, ...(overrides.shipping || {}) },
    pending_classification: {
      ...base.pending_classification,
      ...(overrides.pending_classification || {}),
    },
    financial_review: {
      ...base.financial_review,
      ...(overrides.financial_review || {}),
    },
  }
}

function renderDashboard() {
  return render(
    <MemoryRouter>
      <ManagementDashboard />
    </MemoryRouter>,
  )
}

function deferred() {
  let resolve
  let reject
  const promise = new Promise((resolveFn, rejectFn) => {
    resolve = resolveFn
    reject = rejectFn
  })
  return { promise, resolve, reject }
}

beforeEach(() => {
  vi.resetAllMocks()
  auth = { refresh: vi.fn() }
})

describe('ManagementDashboard', () => {
  it('shows a loading skeleton before rendering cards', async () => {
    const pending = deferred()
    fetchManagementDashboard.mockReturnValue(pending.promise)
    const { container } = renderDashboard()

    expect(screen.getByRole('status')).toHaveTextContent('Carregando visão geral…')
    expect(container.querySelectorAll('.dashboard-skeleton-card')).toHaveLength(6)
    expect(screen.queryByText('Dados de teste (sandbox)')).not.toBeInTheDocument()
    // Shortcuts stay available even while the dashboard is loading.
    expect(screen.getByRole('link', { name: 'Gerenciar pedidos' }))
      .toHaveAttribute('href', '/management/orders')

    pending.resolve({ kind: 'ok', status: 200, dashboard: makeDashboard() })
    expect(await screen.findByText('Dados de teste (sandbox)')).toBeInTheDocument()
  })

  it('renders cards in pt-BR, sandbox badge, informative components and links', async () => {
    fetchManagementDashboard.mockResolvedValue({
      kind: 'ok',
      status: 200,
      dashboard: makeDashboard(),
    })
    renderDashboard()

    expect(await screen.findByText('Dados de teste (sandbox)')).toBeInTheDocument()
    expect(cardValue('Visitas')).toHaveTextContent('1.234')
    expect(cardValue('Visitantes únicos diários estimados')).toHaveTextContent('987')
    expect(cardValue('Pedidos pagos')).toHaveTextContent('2')
    expect(cardValue('Valor vendido')).toHaveTextContent('R$ 1.290,50')
    expect(cardValue('Ticket médio')).toHaveTextContent('R$ 645,25')
    expect(cardValue('Pedidos aguardando ação/envio')).toHaveTextContent('2')
    expect(screen.getByText('R$ 1.200,00')).toBeInTheDocument()
    expect(screen.getByText('R$ 90,50')).toBeInTheDocument()
    expect(screen.queryByText('Estouro')).not.toBeInTheDocument()
    expect(screen.getByText(/Soma dos únicos de cada dia/)).toBeInTheDocument()
    expect(screen.getByText(/Não representa pessoas únicas no período/)).toBeInTheDocument()
    expect(screen.getByText(/Não\s+representam lucro, caixa líquido/)).toBeInTheDocument()
    expect(screen.getByText(/não são somados novamente/)).toBeInTheDocument()
    const summary = document.querySelector('.dashboard-period-summary')
    expect(summary).toHaveTextContent('Período: 21/12/2026 a 27/12/2026')
    expect(summary).toHaveTextContent('Última atualização:')
    expect(screen.getByRole('link', { name: 'Gerenciar pedidos' }))
      .toHaveAttribute('href', '/management/orders')
    expect(screen.getByRole('link', { name: 'Gerenciar pagamentos' }))
      .toHaveAttribute('href', '/management/payments')
    expect(screen.getByRole('link', { name: 'Gerenciar categorias' }))
      .toHaveAttribute('href', '/management/categories')
    expect(screen.getByRole('link', { name: 'Gerenciar produtos' }))
      .toHaveAttribute('href', '/management/products')
    expect(screen.getByRole('img', { name: /visitas e visitantes únicos/i }))
      .toBeInTheDocument()
    expect(screen.getByRole('img', { name: /valor vendido por dia/i }))
      .toBeInTheDocument()
    expect(fetchManagementDashboard).toHaveBeenCalledWith({
      period: '7d',
      from: '',
      to: '',
      signal: expect.any(AbortSignal),
    })
  })

  it('distinguishes zero data, disabled audience collection and empty charts', async () => {
    const zero = makeDashboard({
      environment: 'production',
      is_sandbox: false,
      audience: {
        enabled: false,
        visits: 0,
        estimated_daily_unique_sum: 0,
        series: daySeries().map(date => ({
          date,
          visits: 0,
          estimated_daily_unique: 0,
        })),
      },
      sales: {
        paid_orders: 0,
        revenue: '0.00',
        average_ticket: '0.00',
        product_subtotal: '0.00',
        contracted_shipping: '0.00',
        series: daySeries().map(date => ({
          date,
          paid_orders: 0,
          revenue: '0.00',
        })),
      },
      orders: {
        statuses: {
          awaiting_payment: 0,
          paid: 0,
          cancelled: 0,
          expired: 0,
        },
      },
      shipping: {
        stages: {
          not_started: 0,
          cart: 0,
          purchased: 0,
          label_generated: 0,
          partially_posted: 0,
          posted: 0,
          delivered: 0,
          attention: 0,
          review: 0,
        },
        posted_or_delivered: 0,
        awaiting_action_or_shipment: 0,
      },
    })
    fetchManagementDashboard.mockResolvedValue({
      kind: 'ok',
      status: 200,
      dashboard: zero,
    })
    renderDashboard()

    expect(await screen.findByText(/Coleta de audiência desativada/)).toBeInTheDocument()
    expect(screen.getByText('Sem vendas confirmadas neste período.')).toBeInTheDocument()
    expect(screen.getAllByText('Sem dados no período.')).toHaveLength(2)
    expect(screen.getAllByText('R$ 0,00').length).toBeGreaterThanOrEqual(3)
    expect(screen.queryByText(/pendente\(s\) de classificação/)).not.toBeInTheDocument()
    expect(screen.queryByText(/revisão financeira/)).not.toBeInTheDocument()
    expect(screen.queryByText('Dados de teste (sandbox)')).not.toBeInTheDocument()
  })

  it('shows error state and retries on demand', async () => {
    const user = userEvent.setup()
    fetchManagementDashboard
      .mockResolvedValueOnce({ kind: 'network', status: 0 })
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        dashboard: makeDashboard(),
      })
    renderDashboard()

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Não foi possível conectar ao serviço do painel.',
    )
    await user.click(screen.getByRole('button', { name: 'Tentar novamente' }))
    expect(await screen.findByText('Dados de teste (sandbox)')).toBeInTheDocument()
    expect(fetchManagementDashboard).toHaveBeenCalledTimes(2)
  })

  it('refreshes data and switches period filters including custom dates', async () => {
    const user = userEvent.setup()
    fetchManagementDashboard.mockResolvedValue({
      kind: 'ok',
      status: 200,
      dashboard: makeDashboard(),
    })
    renderDashboard()
    await screen.findByText('Dados de teste (sandbox)')

    await user.click(screen.getByRole('button', { name: 'Hoje' }))
    await waitFor(() => expect(fetchManagementDashboard).toHaveBeenLastCalledWith(
      expect.objectContaining({ period: 'today', from: '', to: '' }),
    ))
    await user.click(screen.getByRole('button', { name: 'Últimos 30 dias' }))
    await waitFor(() => expect(fetchManagementDashboard).toHaveBeenLastCalledWith(
      expect.objectContaining({ period: '30d', from: '', to: '' }),
    ))
    await user.click(screen.getByRole('button', { name: 'Personalizado' }))
    expect(screen.getByLabelText('Data inicial')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Personalizado' }))
      .toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Últimos 30 dias' }))
      .toHaveAttribute('aria-pressed', 'false')

    await user.click(screen.getByRole('button', { name: 'Aplicar' }))
    expect(screen.getByText('Informe a data inicial e a data final.'))
      .toBeInTheDocument()
    await user.type(screen.getByLabelText('Data inicial'), '2026-12-20')
    await user.type(screen.getByLabelText('Data final'), '2026-12-19')
    await user.click(screen.getByRole('button', { name: 'Aplicar' }))
    expect(screen.getByText('A data final deve ser igual ou posterior à inicial.'))
      .toBeInTheDocument()
    await user.clear(screen.getByLabelText('Data final'))
    await user.type(screen.getByLabelText('Data final'), '2026-12-22')
    await user.click(screen.getByRole('button', { name: 'Aplicar' }))
    await waitFor(() => expect(fetchManagementDashboard).toHaveBeenLastCalledWith(
      expect.objectContaining({
        period: 'custom',
        from: '2026-12-20',
        to: '2026-12-22',
      }),
    ))

    const callsBeforeRefresh = fetchManagementDashboard.mock.calls.length
    await user.click(screen.getByRole('button', { name: 'Atualizar' }))
    await waitFor(() => expect(fetchManagementDashboard).toHaveBeenCalledTimes(
      callsBeforeRefresh + 1,
    ))
  })

  it('shows validation errors returned for a custom range', async () => {
    const user = userEvent.setup()
    fetchManagementDashboard
      .mockResolvedValueOnce({
        kind: 'ok',
        status: 200,
        dashboard: makeDashboard(),
      })
      .mockResolvedValueOnce({
        kind: 'validation',
        status: 400,
        fields: { to: ['O intervalo máximo é de 180 dias.'] },
      })
    renderDashboard()
    await screen.findByText('Dados de teste (sandbox)')
    await user.click(screen.getByRole('button', { name: 'Personalizado' }))
    await user.type(screen.getByLabelText('Data inicial'), '2020-01-01')
    await user.type(screen.getByLabelText('Data final'), '2026-12-27')
    await user.click(screen.getByRole('button', { name: 'Aplicar' }))

    expect(await screen.findByText('O intervalo máximo é de 180 dias.'))
      .toBeInTheDocument()
  })

  it('highlights paid versus shipped and persisted shipping progress', async () => {
    fetchManagementDashboard.mockResolvedValue({
      kind: 'ok',
      status: 200,
      dashboard: makeDashboard({
        shipping: {
          stages: {
            not_started: 1,
            cart: 0,
            purchased: 0,
            label_generated: 1,
            partially_posted: 0,
            posted: 1,
            delivered: 0,
            attention: 0,
            review: 0,
          },
          posted_or_delivered: 1,
          awaiting_action_or_shipment: 2,
        },
      }),
    })
    renderDashboard()
    await screen.findByText('Dados de teste (sandbox)')

    expect(screen.getByText(/Pago não significa enviado/)).toBeInTheDocument()
    expect(screen.getByText('Etiqueta gerada — ainda não enviado'))
      .toBeInTheDocument()
    expect(screen.getByText(/Postados ou entregues:/)).toBeInTheDocument()
    expect(screen.getByText(/de 2 pedidos pagos elegíveis/)).toBeInTheDocument()
    expect(screen.getByText('Aguardando pagamento').closest('.dashboard-status'))
      .toHaveClass('dashboard-status--awaiting_payment')
    expect(screen.getByText('Cancelado').closest('.dashboard-status'))
      .toHaveClass('dashboard-status--cancelled')
    expect(screen.getByText('Expirado').closest('.dashboard-status'))
      .toHaveClass('dashboard-status--expired')
  })

  it('shows pending classification and financial review records separately from revenue', async () => {
    fetchManagementDashboard.mockResolvedValue({
      kind: 'ok',
      status: 200,
      dashboard: makeDashboard({
        pending_classification: { paid_orders: 3, total: '300.00' },
        financial_review: { paid_orders: 1, total: '100.00' },
      }),
    })
    renderDashboard()
    await screen.findByText('Dados de teste (sandbox)')

    expect(screen.getByText(/3\s+pedido\(s\) pago\(s\) pendente\(s\) de classificação/))
      .toHaveTextContent('R$ 300,00')
    expect(screen.getByText(/1\s+pedido\(s\) em revisão financeira/))
      .toHaveTextContent('R$ 100,00')
    expect(screen.getAllByText(/não entram no faturamento/)).toHaveLength(2)
  })

  it('defines responsive dashboard styles', () => {
    expect(styles).toMatch(/\.admin-dashboard\{[^}]*border-radius/)
    expect(styles).toMatch(/\.dashboard-card-grid\{[^}]*repeat\(auto-fit,minmax\(12\.5rem,1fr\)\)/)
    expect(styles).toMatch(/@media\(max-width:700px\)\{[^}]*\.admin-dashboard\{/)
  })
})

function daySeries() {
  return [
    '2026-12-21', '2026-12-22', '2026-12-23', '2026-12-24',
    '2026-12-25', '2026-12-26', '2026-12-27',
  ]
}

function cardValue(label) {
  const labelNode = screen.getByText(label, { selector: '.dashboard-card-label' })
  return labelNode.closest('.dashboard-card').querySelector('.dashboard-card-value')
}
