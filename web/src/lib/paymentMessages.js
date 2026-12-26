const REVIEW_MESSAGES = {
  total_paid_amount_mismatch: 'O total pago no Mercado Pago difere do valor aceito no checkout. A loja vai conferir o pagamento manualmente.',
  payment_paid_amount_mismatch: 'O valor pago na transação do Mercado Pago difere do valor aceito no checkout. A loja vai conferir o pagamento manualmente.',
  payment_amount_mismatch: 'O valor solicitado na transação do Mercado Pago difere do valor aceito no checkout. A loja vai conferir o pagamento manualmente.',
  total_amount_mismatch: 'O total solicitado na order do Mercado Pago difere do valor aceito no checkout. A loja vai conferir o pagamento manualmente.',
  provider_would_charge_buyer_interest: 'O Mercado Pago informou custo de parcelamento para o comprador. A loja vai conferir o pagamento manualmente.',
  installments_cost_unverified: 'Não foi possível confirmar no Mercado Pago quem paga os juros do parcelamento. A loja vai conferir o pagamento manualmente.',
  installments_mismatch: 'A quantidade de parcelas no Mercado Pago difere da escolhida no pedido. A loja vai conferir o parcelamento manualmente.',
}

const DEFAULT_REVIEW_MESSAGE = (
  'O pedido permanece reservado enquanto a cobrança é verificada. Não gere outra cobrança.'
)

export function paymentReviewMessage(failureCode) {
  return REVIEW_MESSAGES[failureCode] ?? DEFAULT_REVIEW_MESSAGE
}

export function paymentMethodLabel(payment) {
  if (!payment) return ''
  if (payment.method === 'pix') return 'Pix à vista'
  if (payment.installments <= 1) return 'Cartão de crédito à vista'
  return `Cartão de crédito parcelado em ${payment.installments}x`
}
