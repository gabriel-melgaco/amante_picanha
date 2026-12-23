import { describe, expect, it } from 'vitest'
import { quoteErrorMessage } from './shippingQuoteMessages.js'

describe('quoteErrorMessage', () => {
  it('maps quote failures to the existing checkout copy', () => {
    const cases = [
      ['quote_no_options', 'Nenhuma opção de frete está disponível para este endereço.'],
      ['quote_packing_unavailable', 'Não foi possível montar os volumes do carrinho para envio.'],
      ['quote_item_unavailable', 'Um ou mais itens do carrinho estão indisponíveis para cotação. Revise o carrinho.'],
      ['rate_limited', 'Muitas cotações em pouco tempo. Aguarde antes de tentar novamente.'],
      ['provider_timeout', 'O Melhor Envio demorou para responder. Tente calcular o frete novamente.'],
      ['anonymous', 'Sua sessão mudou. Entre novamente para calcular o frete.'],
      ['csrf', 'Sua sessão de segurança expirou. Tente calcular o frete novamente.'],
      ['quote_expired', 'A cotação expirou. Calcule o frete novamente.'],
    ]
    for (const [kind, message] of cases) {
      expect(quoteErrorMessage({ kind })).toBe(message)
    }
  })

  it('uses the existing fallback for unknown failures', () => {
    expect(quoteErrorMessage({ kind: 'unknown' })).toBe(
      'Não foi possível calcular o frete agora. Seu carrinho foi mantido.',
    )
    expect(quoteErrorMessage(null)).toBe(
      'Não foi possível calcular o frete agora. Seu carrinho foi mantido.',
    )
  })
})
