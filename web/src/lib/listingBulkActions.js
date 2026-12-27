export const BULK_ACTIONS = [
  { action: 'publish', label: 'Publicar', done: 'publicado(s)' },
  { action: 'pause', label: 'Pausar', done: 'pausado(s)' },
  { action: 'resume', label: 'Retomar', done: 'retomado(s)' },
  {
    action: 'republish',
    label: 'Publicar novamente',
    done: 'publicado(s) novamente',
  },
  { action: 'end', label: 'Encerrar', done: 'encerrado(s)' },
]

const ELIGIBLE_STATES = {
  publish: ['draft'],
  pause: ['scheduled', 'published'],
  resume: ['paused'],
  republish: ['ended'],
  end: ['scheduled', 'published', 'paused'],
}

export function eligibleForBulkAction(action, state) {
  return Boolean(ELIGIBLE_STATES[action]?.includes(state))
}

export function bulkActionSummary({ action, done, failed, skipped, noun }) {
  const definition = BULK_ACTIONS.find(item => item.action === action)
  const parts = [`${done} ${noun} ${definition.done}`]
  if (failed > 0) parts.push(`${failed} falharam`)
  if (skipped > 0) {
    parts.push(`${skipped} ignorado(s) por situação incompatível`)
  }
  const summary = `${parts.join('; ')}.`
  return failed > 0
    ? `${summary} Confira a lista antes de tentar de novo.`
    : summary
}
