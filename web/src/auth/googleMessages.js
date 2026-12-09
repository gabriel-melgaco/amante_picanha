const ACCOUNT_EXISTS =
  'Já existe uma conta com este e-mail. Entre com sua senha e vincule o Google em Minha conta.'
const REAUTH =
  'Confirme sua senha em Minha conta antes de vincular o Google.'
const GENERIC =
  'Não foi possível concluir a entrada com Google. Tente novamente.'

const MESSAGES = {
  cancelled: 'A entrada com Google foi cancelada.',
  access_denied: 'A entrada com Google foi cancelada.',
  denied: 'A entrada com Google foi cancelada.',
  google_account_exists: ACCOUNT_EXISTS,
  google_email_unverified:
    'O Google não confirmou um e-mail verificável. Entre com sua senha ou use outra conta.',
  google_authentication_required:
    'Sua sessão não está ativa. Entre novamente para continuar.',
  google_account_inactive:
    'Esta conta está inativa. A entrada com Google não reativa contas.',
  google_email_verification_required:
    'Confirme o e-mail da sua conta local antes de vincular o Google.',
  google_reauthentication_required: REAUTH,
  reauthentication_required: REAUTH,
  google_reauthentication_unavailable:
    'Esta conta não tem uma senha utilizável para confirmar a vinculação.',
  google_link_conflict:
    'Esta conta do Google já está vinculada a outra conta local.',
  connected_other:
    'Esta conta do Google já está vinculada a outra conta local.',
  signup_closed: 'O cadastro está indisponível no momento.',
  permission_denied: GENERIC,
  unknown: GENERIC,
  server_error: GENERIC,
}

export function googleReturnMessage(error) {
  return MESSAGES[error] ?? GENERIC
}
