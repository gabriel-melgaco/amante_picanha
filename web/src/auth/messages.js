const COMMON = {
  csrf: 'Sua sessão de segurança expirou. Tente novamente.',
  rate_limited: 'Muitas tentativas. Aguarde alguns minutos e tente de novo.',
  disabled: 'A autenticação está indisponível no momento. Você pode continuar navegando pelo catálogo.',
  network: 'Não foi possível conectar. Verifique sua internet e tente de novo.',
  timeout: 'A conexão demorou demais. Tente novamente.',
  server: 'O serviço está instável. Tente novamente em instantes.',
  ambiguous: 'Não sabemos se a operação foi concluída. Verifique sua conta antes de tentar de novo.',
}

const LOGIN_AMBIGUOUS = 'Não sabemos se o acesso foi concluído. Recarregue a página ou confira “Minha conta” antes de tentar de novo.'
const SIGNUP_AMBIGUOUS = 'Não sabemos se o cadastro foi concluído. Verifique seu e-mail, inclusive o spam, antes de tentar de novo. Se a conta já existir, use Entrar ou Esqueci minha senha.'
const RESET_REQUEST_AMBIGUOUS = 'Não sabemos se o pedido foi concluído. Verifique seu e-mail, inclusive o spam, antes de pedir outro link.'

function isAmbiguous(result) {
  return ['network', 'timeout', 'server', 'ambiguous'].includes(result.kind)
}

export function loginMessage(result) {
  if (isAmbiguous(result)) return LOGIN_AMBIGUOUS
  if (result.kind === 'invalid' && result.status === 400) {
    return 'E-mail ou senha não conferem.'
  }
  if (result.kind === 'invalid') {
    return 'Não foi possível entrar. Verifique seus dados ou confirme seu e-mail.'
  }
  return COMMON[result.kind] ?? 'Não foi possível entrar. Tente novamente.'
}

export function signupMessage(result) {
  if (isAmbiguous(result)) return SIGNUP_AMBIGUOUS
  if (result.kind === 'invalid') {
    return result.fields?.general ?? 'Verifique os campos destacados.'
  }
  return COMMON[result.kind] ?? 'Não foi possível criar a conta. Tente novamente.'
}

export function passwordResetRequestMessage(result) {
  if (isAmbiguous(result)) return RESET_REQUEST_AMBIGUOUS
  if (result.kind === 'invalid') {
    return result.fields?.email ?? 'Verifique o e-mail informado.'
  }
  return COMMON[result.kind] ?? 'Não foi possível solicitar a recuperação. Tente novamente.'
}

export function commonMessage(result, fallback) {
  return COMMON[result.kind] ?? fallback
}
