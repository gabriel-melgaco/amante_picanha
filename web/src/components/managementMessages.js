export function fieldText(messages) {
  if (Array.isArray(messages)) return messages.join(' ')
  return typeof messages === 'string' ? messages : ''
}

export function firstFieldError(fields) {
  for (const [field, messages] of Object.entries(fields || {})) {
    const text = fieldText(messages)
    if (text) return { field, text }
  }
  return null
}

export function adminErrorMessage(kind) {
  if (kind === 'anonymous') {
    return 'Sua sessão expirou. Entre novamente para continuar.'
  }
  if (kind === 'denied' || kind === 'forbidden') {
    return 'Acesso administrativo negado.'
  }
  if (kind === 'verification_required') {
    return 'Confirme seu e-mail para continuar.'
  }
  if (kind === 'inactive') return 'Sua conta está inativa.'
  if (kind === 'csrf') {
    return 'A sessão de segurança expirou. Recarregue a página e tente de novo.'
  }
  if (kind === 'network' || kind === 'timeout') {
    return 'Não foi possível conectar ao serviço de produtos.'
  }
  if (kind === 'storage_unavailable') {
    return 'O armazenamento de imagens está indisponível.'
  }
  if (kind === 'payload_too_large') return 'O arquivo é muito grande.'
  if (kind === 'unsupported_media_type') {
    return 'Formato de envio não suportado.'
  }
  return 'Não foi possível concluir a operação.'
}
