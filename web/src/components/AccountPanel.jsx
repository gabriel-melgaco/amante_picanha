import { useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'
import { commonMessage } from '../auth/messages.js'
import AuthAlert from './AuthAlert.jsx'
import CustomerData from '../pages/CustomerData.jsx'
import Addresses from '../pages/Addresses.jsx'

export default function AccountPanel({ open, onClose }) {
  const { status, user, capabilities, logout } = useAuth()
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const dialogRef = useRef(null)
  const closeRef = useRef(null)
  const previousFocus = useRef(null)
  const request = useRef(null)
  const mounted = useRef(true)
  const closeHandler = useRef(onClose)
  const [view, setView] = useState('menu')
  const [pending, setPending] = useState(false)
  const [alert, setAlert] = useState('')

  const ownerId = status === 'authenticated' ? user?.id ?? null : null
  const canAccessAdmin = (
    status === 'authenticated'
    && capabilities?.can_access_admin === true
  )
  const previousOwner = useRef(ownerId)
  const lastPath = useRef(pathname)
  const currentPath = pathname.replace(/\/+$/, '').toLowerCase()

  useEffect(() => {
    closeHandler.current = onClose
  }, [onClose])

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      request.current?.abort()
    }
  }, [])

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return undefined

    function handleClose() {
      closeHandler.current?.()
      setView('menu')
      setAlert('')
      let target = previousFocus.current
      if (!target || target === document.body) target = document.getElementById('account-nav')
      previousFocus.current = null
      if (target && document.body.contains(target)) target.focus()
    }

    dialog.addEventListener('close', handleClose)
    return () => {
      dialog.removeEventListener('close', handleClose)
      if (dialog.open) dialog.close()
    }
  }, [])

  useEffect(() => {
    const dialog = dialogRef.current
    if (!dialog) return
    if (open && !dialog.open) {
      previousFocus.current = document.activeElement
      dialog.showModal()
      closeRef.current?.focus()
      return
    }
    if (!open && dialog.open) dialog.close()
  }, [open])

  useEffect(() => {
    if (previousOwner.current === ownerId) return
    previousOwner.current = ownerId
    dialogRef.current?.close()
  }, [ownerId])

  useEffect(() => {
    if (lastPath.current === pathname) return
    lastPath.current = pathname
    dialogRef.current?.close()
  }, [pathname])

  async function handleLogout() {
    if (pending) return
    setPending(true)
    setAlert('')
    request.current?.abort()
    const controller = new AbortController()
    request.current = controller
    const result = await logout({ signal: controller.signal })
    if (!mounted.current) return
    setPending(false)

    if (result.kind === 'logged_out') {
      dialogRef.current?.close()
      navigate('/', { replace: true })
      return
    }

    setAlert(
      result.kind === 'ambiguous'
        ? 'Não foi possível confirmar a saída. Verifique sua sessão e tente de novo.'
        : commonMessage(result, 'Não foi possível sair. Tente novamente.'),
    )
  }

  function selectView(next) {
    if (pending) return
    setAlert('')
    const samePage = next === 'personal' ? '/account/customer' : '/account/addresses'
    if (currentPath === samePage) {
      dialogRef.current?.close()
      return
    }
    setView(next)
  }

  function handleAdminArea() {
    if (pending) return
    setAlert('')
    dialogRef.current?.close()
    navigate('/management')
  }

  function handleOrders() {
    if (pending) return
    setAlert('')
    dialogRef.current?.close()
    navigate('/account/orders')
  }

  function handleDialogClick(event) {
    if (pending) return
    const dialog = dialogRef.current
    if (!dialog || event.target !== dialog) return
    if (dialog.querySelector('dialog[open]')) return
    const rect = dialog.getBoundingClientRect()
    const outside = (
      event.clientX <= rect.left
      || event.clientX >= rect.right
      || event.clientY <= rect.top
      || event.clientY >= rect.bottom
    )
    if (outside) dialog.close()
  }

  return (
    <dialog
      id="account-panel"
      ref={dialogRef}
      className="account-panel"
      aria-labelledby="account-panel-title"
      aria-modal="true"
      onCancel={event => {
        if (pending) event.preventDefault()
      }}
      onClick={handleDialogClick}
    >
      {open && (
        <>
          <header className="account-panel-header">
            <div className="dialog-title">
              <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="8" r="3.2" />
                <path d="M5.5 20c.8-3.4 3.2-5.2 6.5-5.2s5.7 1.8 6.5 5.2" />
              </svg>
              <h2 id="account-panel-title">Minha conta</h2>
            </div>
            <div className="account-panel-buttons">
              {view !== 'menu' && (
                <button type="button" onClick={() => setView('menu')} disabled={pending}>
                  Voltar
                </button>
              )}
              <button
                ref={closeRef}
                type="button"
                onClick={() => dialogRef.current?.close()}
                disabled={pending}
              >
                Fechar
              </button>
            </div>
          </header>
          <div className="account-panel-body">
            <AuthAlert tone="error" autoFocus>{alert}</AuthAlert>
            {view === 'menu' && (
              <>
                <div className="account-meta">
                  <p><strong>{user?.display_name}</strong></p>
                  {user?.display_name !== user?.email && <p>{user?.email}</p>}
                </div>
                <div className="account-panel-menu">
                  <button
                    type="button"
                    className="account-panel-option"
                    onClick={() => selectView('personal')}
                    disabled={pending}
                  >
                    <span className="account-panel-option-label">
                      <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                        <circle cx="12" cy="8" r="3.2" />
                        <path d="M5.5 20c.8-3.4 3.2-5.2 6.5-5.2s5.7 1.8 6.5 5.2" />
                      </svg>
                      Informações pessoais
                    </span>
                  </button>
                  <button
                    type="button"
                    className="account-panel-option"
                    onClick={() => selectView('addresses')}
                    disabled={pending}
                  >
                    <span className="account-panel-option-label">
                      <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M12 21s7-5.4 7-11a7 7 0 1 0-14 0c0 5.6 7 11 7 11Z" />
                        <circle cx="12" cy="10" r="2.5" />
                      </svg>
                      Meus endereços
                    </span>
                  </button>
                  {canAccessAdmin && (
                    <button
                      type="button"
                      className="account-panel-option"
                      onClick={handleAdminArea}
                      disabled={pending}
                    >
                      <span className="account-panel-option-label">
                        <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                          <path d="M4 20h16" />
                          <path d="M6 20V9l6-4 6 4v11" />
                          <path d="M10 20v-5h4v5" />
                        </svg>
                        Área administrativa
                      </span>
                    </button>
                  )}
                  <button
                    type="button"
                    className="account-panel-option"
                    onClick={handleOrders}
                    disabled={pending}
                  >
                    <span className="account-panel-option-label">
                      <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M6 3h12v18l-3-2-3 2-3-2-3 2V3Z" />
                        <path d="M9 8h6M9 12h6" />
                      </svg>
                      Meus pedidos
                    </span>
                  </button>
                </div>
                <div className="account-actions">
                  <button className="account-submit" type="button" onClick={handleLogout} disabled={pending}>
                    <span className="account-panel-option-label">
                      <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M10 4H5v16h5" />
                        <path d="M14 8l4 4-4 4" />
                        <path d="M18 12H9" />
                      </svg>
                      {pending ? 'Saindo…' : 'Sair'}
                    </span>
                  </button>
                </div>
              </>
            )}
            {view === 'personal' && <CustomerData embedded />}
            {view === 'addresses' && (
              <Addresses embedded onOpenCustomer={() => selectView('personal')} />
            )}
          </div>
        </>
      )}
    </dialog>
  )
}
