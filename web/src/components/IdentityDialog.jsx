import { useEffect, useRef } from 'react'

function detailRows(snapshot) {
  if (snapshot.person_type === 'PF') {
    return [
      ['Tipo de pessoa', 'Pessoa física (PF)'],
      ['CPF', snapshot.document],
      ['Nome completo', snapshot.full_name],
      ['Telefone', snapshot.phone],
    ]
  }
  return [
    ['Tipo de pessoa', 'Pessoa jurídica (PJ)'],
    ['CNPJ', snapshot.document],
    ['Razão social', snapshot.legal_name],
    ...(snapshot.trade_name ? [['Nome fantasia', snapshot.trade_name]] : []),
    ['Responsável', snapshot.responsible_name],
    ['Telefone', snapshot.phone],
  ]
}

export default function IdentityDialog({ open, snapshot, pending, onClose, onConfirm }) {
  const dialogRef = useRef(null)
  const previousFocus = useRef(null)
  const closeRef = useRef(onClose)

  useEffect(() => {
    closeRef.current = onClose
  }, [onClose])

  useEffect(() => {
    if (!open) return undefined
    const dialog = dialogRef.current
    previousFocus.current = document.activeElement
    if (!dialog) return undefined

    if (typeof dialog.showModal === 'function') {
      dialog.showModal()
    } else {
      dialog.setAttribute('open', '')
    }
    dialog.querySelector('[data-dialog-focus]')?.focus()

    function handleClose() {
      closeRef.current?.()
    }
    dialog.addEventListener('close', handleClose)

    return () => {
      dialog.removeEventListener('close', handleClose)
      if (dialog.open) dialog.open = false
      const target = previousFocus.current
      if (target && document.body.contains(target)) target.focus()
    }
  }, [open])

  if (!open || !snapshot) return null

  return (
    <dialog
      ref={dialogRef}
      className="identity-dialog"
      aria-labelledby="identity-dialog-title"
      aria-describedby="identity-dialog-warning"
      aria-modal="true"
      onCancel={event => {
        if (pending) event.preventDefault()
      }}
    >
      <div className="dialog-title">
        <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 3l7 3v5c0 4.2-2.8 7.6-7 9-4.2-1.4-7-4.8-7-9V6l7-3Z" />
          <path d="m9 12 2 2 4-4" />
        </svg>
        <h2 id="identity-dialog-title" data-dialog-focus tabIndex={-1}>
          Confira seu cadastro
        </h2>
      </div>
      <p id="identity-dialog-warning" className="identity-warning">
        Confira os dados. Após confirmar, você não poderá alterar o tipo de
        pessoa nem o CPF/CNPJ. Correções deverão ser solicitadas à
        administração.
      </p>
      <dl className="identity-review">
        {detailRows(snapshot).map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <div className="account-actions">
        <button
          className="account-submit"
          type="button"
          onClick={onConfirm}
          disabled={pending}
        >
          {pending ? 'Confirmando…' : 'Confirmar e salvar'}
        </button>
        <button
          className="account-secondary"
          type="button"
          onClick={onClose}
          disabled={pending}
        >
          Voltar e corrigir
        </button>
      </div>
    </dialog>
  )
}
