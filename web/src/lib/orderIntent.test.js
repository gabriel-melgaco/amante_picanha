import { beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ORDER_INTENT_KEY,
  clearOrderIntent,
  newOrderOperationId,
  readOrderIntent,
  saveOrderIntent,
} from './orderIntent.js'

const QUOTE_ID = '123e4567-e89b-12d3-a456-426614174000'
const OPERATION_ID = '11111111-1111-4111-8111-111111111111'

beforeEach(() => {
  localStorage.clear()
  vi.unstubAllGlobals()
})

describe('checkout order intent persistence', () => {
  it('persists the exact intention before the network call and reads by owner', () => {
    const intent = saveOrderIntent({
      userId: 7,
      quoteId: QUOTE_ID,
      serviceId: 10,
      operationId: OPERATION_ID,
    })
    expect(intent).toEqual({
      version: 1,
      userId: 7,
      quote_id: QUOTE_ID,
      service_id: 10,
      operation_id: OPERATION_ID,
    })
    expect(ORDER_INTENT_KEY).toBe('amante-da-picanha.checkout.order.v1')
    expect(JSON.parse(localStorage.getItem(ORDER_INTENT_KEY))).toEqual(intent)
    expect(readOrderIntent(7)).toEqual(intent)
    expect(readOrderIntent(8)).toBeNull()
  })

  it('clears only the stored pending intention', () => {
    saveOrderIntent({
      userId: 7,
      quoteId: QUOTE_ID,
      serviceId: 10,
      operationId: OPERATION_ID,
    })
    clearOrderIntent()
    expect(localStorage.getItem(ORDER_INTENT_KEY)).toBeNull()
    expect(readOrderIntent(7)).toBeNull()
  })

  it('rejects corrupt, extra-key, wrong-owner and invalid intents', () => {
    for (const raw of [
      'not-json',
      '[]',
      JSON.stringify({
        version: 1,
        userId: 7,
        quote_id: QUOTE_ID,
        service_id: 10,
        operation_id: OPERATION_ID,
        price: '1.00',
      }),
      JSON.stringify({
        version: 2,
        userId: 7,
        quote_id: QUOTE_ID,
        service_id: 10,
        operation_id: OPERATION_ID,
      }),
      JSON.stringify({
        version: 1,
        userId: 7,
        quote_id: 'bad',
        service_id: 10,
        operation_id: OPERATION_ID,
      }),
      JSON.stringify({
        version: 1,
        userId: 7,
        quote_id: QUOTE_ID,
        service_id: 0,
        operation_id: OPERATION_ID,
      }),
      JSON.stringify({
        version: 1,
        userId: 7,
        quote_id: QUOTE_ID,
        service_id: 10,
        operation_id: 'bad',
      }),
    ]) {
      localStorage.setItem(ORDER_INTENT_KEY, raw)
      expect(readOrderIntent(7)).toBeNull()
    }
  })

  it('generates UUID operation identifiers', () => {
    expect(newOrderOperationId()).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i,
    )
    expect(newOrderOperationId()).not.toBe(newOrderOperationId())
  })
})
