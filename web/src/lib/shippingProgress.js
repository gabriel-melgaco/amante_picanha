export const SHIPPING_PROGRESS_LABELS = {
  not_paid: 'Pagamento não confirmado',
  not_started: 'Não iniciado',
  cart: 'No carrinho',
  purchased: 'Frete comprado',
  label_generated: 'Etiqueta gerada — ainda não enviado',
  partially_posted: 'Parcialmente enviado',
  posted: 'Enviado',
  delivered: 'Entregue',
  attention: 'Atenção no envio',
  review: 'Revisar envio',
}

const EXCLUDED_STATUSES = new Set(['cancelled', 'expired'])
const CART_STATUSES = new Set(['cart_preparing', 'pending'])
const POSTED_STATUSES = new Set(['posted', 'delivered'])
const ALERT_LABELS = {
  cart_failed: 'Falha no carrinho',
  cart_uncertain: 'Carrinho incerto',
  purchase_uncertain: 'Compra incerta',
  generate_uncertain: 'Geração incerta',
  undelivered: 'Não entregue',
  paused: 'Envio pausado',
  suspended: 'Envio suspenso',
}
const ALERT_ORDER = Object.keys(ALERT_LABELS)

function progress(stage, alert = '') {
  return { stage, label: SHIPPING_PROGRESS_LABELS[stage], alert }
}

export function shippingProgressFromOrder(order) {
  if (!order || order.status !== 'paid') return progress('not_paid')
  const shipments = Array.isArray(order.melhor_envio?.shipments)
    ? order.melhor_envio.shipments
    : []
  if (shipments.length === 0) return progress('not_started')
  const attempt = Math.max(...shipments.map(item => item.attempt))
  const current = shipments.filter(item => item.attempt === attempt)
  const eligible = current.filter(item => !EXCLUDED_STATUSES.has(item.status))
  if (eligible.length === 0) {
    return progress(
      'attention',
      current.every(item => item.status === 'expired')
        ? 'Envio expirado'
        : 'Envio cancelado',
    )
  }
  const statuses = eligible.map(item => item.status)
  const alertKey = ALERT_ORDER.find(status => statuses.includes(status))
  const alert = alertKey ? ALERT_LABELS[alertKey] : ''
  const normal = statuses.filter(status => !Object.hasOwn(ALERT_LABELS, status))
  if (normal.length === 0) {
    return progress('attention', alert || 'Verifique o envio no detalhe.')
  }
  if (!alert && normal.every(status => status === 'delivered')) {
    return progress('delivered')
  }
  if (!alert && normal.every(status => POSTED_STATUSES.has(status))) {
    return progress('posted')
  }
  if (normal.some(status => POSTED_STATUSES.has(status))) {
    return progress('partially_posted', alert)
  }
  if (normal.some(status => CART_STATUSES.has(status))) {
    return progress('cart', alert)
  }
  if (normal.includes('released')) return progress('purchased', alert)
  if (normal.some(status => ['generated', 'received'].includes(status))) {
    return progress('label_generated', alert)
  }
  return progress('attention', alert || 'Verifique o envio no detalhe.')
}
