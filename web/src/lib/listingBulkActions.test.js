import { describe, expect, it } from 'vitest'
import {
  BULK_ACTIONS,
  bulkActionSummary,
  eligibleForBulkAction,
} from './listingBulkActions.js'

describe('listingBulkActions', () => {
  it('defines the five actions and their eligible states', () => {
    expect(BULK_ACTIONS.map(item => item.action)).toEqual([
      'publish', 'pause', 'resume', 'republish', 'end',
    ])
    expect(eligibleForBulkAction('publish', 'draft')).toBe(true)
    expect(eligibleForBulkAction('publish', 'published')).toBe(false)
    expect(eligibleForBulkAction('pause', 'scheduled')).toBe(true)
    expect(eligibleForBulkAction('pause', 'published')).toBe(true)
    expect(eligibleForBulkAction('pause', 'paused')).toBe(false)
    expect(eligibleForBulkAction('resume', 'paused')).toBe(true)
    expect(eligibleForBulkAction('resume', 'draft')).toBe(false)
    expect(eligibleForBulkAction('republish', 'ended')).toBe(true)
    expect(eligibleForBulkAction('republish', 'paused')).toBe(false)
    expect(eligibleForBulkAction('end', 'scheduled')).toBe(true)
    expect(eligibleForBulkAction('end', 'published')).toBe(true)
    expect(eligibleForBulkAction('end', 'paused')).toBe(true)
    expect(eligibleForBulkAction('end', 'draft')).toBe(false)
    expect(eligibleForBulkAction('unknown', 'draft')).toBe(false)
  })

  it('builds success, skipped and partial-failure summaries', () => {
    expect(bulkActionSummary({
      action: 'publish', done: 2, failed: 0, skipped: 0,
      noun: 'anúncio(s)',
    })).toBe('2 anúncio(s) publicado(s).')
    expect(bulkActionSummary({
      action: 'republish', done: 1, failed: 0, skipped: 1,
      noun: 'kit(s)',
    })).toBe(
      '1 kit(s) publicado(s) novamente; 1 ignorado(s) por situação incompatível.',
    )
    expect(bulkActionSummary({
      action: 'pause', done: 1, failed: 1, skipped: 2, noun: 'kit(s)',
    })).toBe(
      '1 kit(s) pausado(s); 1 falharam; 2 ignorado(s) por situação incompatível. '
      + 'Confira a lista antes de tentar de novo.',
    )
    expect(bulkActionSummary({
      action: 'end', done: 0, failed: 2, skipped: 0, noun: 'anúncio(s)',
    })).toBe(
      '0 anúncio(s) encerrado(s); 2 falharam. '
      + 'Confira a lista antes de tentar de novo.',
    )
  })
})
