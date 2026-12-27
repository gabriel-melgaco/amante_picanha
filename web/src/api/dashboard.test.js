import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetAuthApiForTests } from './accounts.js'
import {
  DASHBOARD_ENDPOINT,
  fetchManagementDashboard,
  validDashboard,
} from './dashboard.js'

function jsonResponse(body, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
  }
}

function dashboard(overrides = {}) {
  const base = {
    environment: 'sandbox',
    is_sandbox: true,
    financial_scope: 'commercial_revenue',
    generated_at: '2026-12-27T15:00:00.123456+00:00',
    timezone: 'America/Sao_Paulo',
    period: {
      key: '7d',
      start: '2026-12-21',
      end: '2026-12-27',
      days: 7,
    },
    audience: {
      enabled: true,
      visits: 10,
      estimated_daily_unique_sum: 8,
      series: [
        '2026-12-21', '2026-12-22', '2026-12-23', '2026-12-24',
        '2026-12-25', '2026-12-26', '2026-12-27',
      ].map(date => ({ date, visits: 1, estimated_daily_unique: 1 })),
    },
    sales: {
      reference: 'paid_at',
      paid_orders: 1,
      revenue: '120.00',
      average_ticket: '120.00',
      product_subtotal: '100.00',
      contracted_shipping: '20.00',
      series: [
        '2026-12-21', '2026-12-22', '2026-12-23', '2026-12-24',
        '2026-12-25', '2026-12-26', '2026-12-27',
      ].map(date => ({ date, paid_orders: 0, revenue: '0.00' })),
    },
    orders: {
      reference: 'created_at',
      statuses: {
        awaiting_payment: 0,
        paid: 1,
        cancelled: 0,
        expired: 0,
      },
    },
    shipping: {
      reference: 'paid_at',
      stages: {
        not_started: 1,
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
      awaiting_action_or_shipment: 1,
    },
    pending_classification: { paid_orders: 0, total: '0.00' },
    financial_review: { paid_orders: 0, total: '0.00' },
  }
  return { ...base, ...overrides }
}

let fetchMock

beforeEach(() => {
  fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
  resetAuthApiForTests()
})

describe('dashboard API', () => {
  it('builds period queries and returns the validated dashboard', async () => {
    fetchMock.mockResolvedValue(jsonResponse(dashboard()))
    const result = await fetchManagementDashboard({ period: '30d' })
    expect(result).toEqual({
      kind: 'ok',
      status: 200,
      dashboard: dashboard(),
    })
    expect(fetchMock.mock.calls[0][0]).toBe(
      `${DASHBOARD_ENDPOINT}?period=30d`,
    )

    await fetchManagementDashboard({
      period: 'custom',
      from: '2026-12-20',
      to: '2026-12-22',
    })
    expect(fetchMock.mock.calls[1][0]).toBe(
      `${DASHBOARD_ENDPOINT}?period=custom&from=2026-12-20&to=2026-12-22`,
    )
  })

  it('rejects malformed dashboard payloads', async () => {
    fetchMock.mockResolvedValue(jsonResponse(dashboard({
      sales: { paid_orders: 1 },
    })))
    await expect(fetchManagementDashboard()).resolves.toEqual({
      kind: 'invalid_response',
      status: 200,
    })
    expect(validDashboard(dashboard())).toBe(true)
    const badMoney = dashboard()
    badMoney.sales.revenue = '12.5'
    expect(validDashboard(badMoney)).toBe(false)
    const badLength = dashboard()
    badLength.audience.series.pop()
    expect(validDashboard(badLength)).toBe(false)
    const inconsistent = dashboard({ is_sandbox: false })
    expect(validDashboard(inconsistent)).toBe(false)
    const extraKey = { ...dashboard(), extra: true }
    expect(validDashboard(extraKey)).toBe(false)
  })

  it('maps authentication, authorization, validation and server failures', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ code: 'authentication_required' }, 401))
    await expect(fetchManagementDashboard()).resolves.toEqual({
      kind: 'anonymous',
      status: 401,
      code: 'authentication_required',
    })

    fetchMock.mockResolvedValueOnce(jsonResponse({ code: 'admin_access_denied' }, 403))
    await expect(fetchManagementDashboard()).resolves.toEqual({
      kind: 'denied',
      status: 403,
      code: 'admin_access_denied',
    })

    fetchMock.mockResolvedValueOnce(jsonResponse({
      code: 'validation_error',
      fields: { to: ['O intervalo máximo é de 180 dias.'] },
    }, 400))
    await expect(fetchManagementDashboard()).resolves.toEqual({
      kind: 'validation',
      status: 400,
      code: 'validation_error',
      fields: { to: ['O intervalo máximo é de 180 dias.'] },
    })

    fetchMock.mockResolvedValueOnce(jsonResponse({ code: 'boom' }, 500))
    await expect(fetchManagementDashboard()).resolves.toEqual({
      kind: 'server',
      status: 500,
      code: 'boom',
    })
  })

  it('maps network and abort failures', async () => {
    fetchMock.mockRejectedValueOnce(new Error('offline'))
    await expect(fetchManagementDashboard()).resolves.toEqual({
      kind: 'network',
      status: 0,
    })
    const controller = new AbortController()
    controller.abort()
    await expect(fetchManagementDashboard({ signal: controller.signal }))
      .resolves.toEqual({ kind: 'aborted', status: 0 })
  })
})
