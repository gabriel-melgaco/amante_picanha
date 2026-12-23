export function quoteErrorMessage(result) {
  switch (result?.kind) {
    case 'reauthorization_required':
      return 'A conexão com o Melhor Envio precisa ser reautorizada pelo administrador.'
    case 'disabled':
    case 'not_configured':
    case 'not_connected':
      return 'A cotação de frete não está disponível no momento.'
    case 'provider_timeout':
      return 'O Melhor Envio demorou para responder. Tente calcular o frete novamente.'
    case 'provider_unavailable':
      return 'O serviço de frete está indisponível no momento. Tente novamente.'
    case 'rate_limited':
      return 'Muitas cotações em pouco tempo. Aguarde antes de tentar novamente.'
    case 'invalid_response':
      return 'Não foi possível ler a resposta de frete. Tente novamente.'
    case 'quote_no_options':
      return 'Nenhuma opção de frete está disponível para este endereço.'
    case 'quote_packing_unavailable':
      return 'Não foi possível montar os volumes do carrinho para envio.'
    case 'quote_item_unavailable':
      return 'Um ou mais itens do carrinho estão indisponíveis para cotação. Revise o carrinho.'
    case 'quote_origin_unavailable':
      return 'A origem de envio ainda não está configurada.'
    case 'profile_required':
    case 'profile_incomplete':
    case 'address_incomplete':
      return 'Revise o cadastro e o endereço antes de calcular o frete.'
    case 'timeout':
      return 'A cotação demorou demais. Seu carrinho foi mantido.'
    case 'network':
      return 'Não foi possível conectar ao serviço de frete. Seu carrinho foi mantido.'
    case 'server':
      return 'Não foi possível calcular o frete agora. Tente novamente.'
    case 'csrf':
      return 'Sua sessão de segurança expirou. Tente calcular o frete novamente.'
    case 'anonymous':
    case 'inactive':
    case 'verification_required':
      return 'Sua sessão mudou. Entre novamente para calcular o frete.'
    case 'quote_expired':
      return 'A cotação expirou. Calcule o frete novamente.'
    default:
      return 'Não foi possível calcular o frete agora. Seu carrinho foi mantido.'
  }
}
