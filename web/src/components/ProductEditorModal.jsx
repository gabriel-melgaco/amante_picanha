import { useEffect, useRef } from 'react'

import AuthAlert from './AuthAlert.jsx'

export default function ProductEditorModal({
  title,
  eyebrow = 'Produto',
  tab = 'product',
  onTab,
  showVariantsTab = false,
  onClose,
  closeDisabled = false,
  alert,
  productPanel,
  variantsPanel,
}) {
  const dialog = useRef(null)
  const previousFocus = useRef(null)
  const closeRef = useRef(onClose)
  const disabledRef = useRef(closeDisabled)

  useEffect(() => {
    closeRef.current = onClose
    disabledRef.current = closeDisabled
  }, [onClose, closeDisabled])

  useEffect(() => {
    previousFocus.current = document.activeElement
    document.body.classList.add('dialog-open')
    dialog.current
      ?.querySelector('[data-dialog-focus], input, select, textarea, button')
      ?.focus()
    return () => {
      document.body.classList.remove('dialog-open')
      const target = previousFocus.current
      if (target && document.body.contains(target)) target.focus()
    }
  }, [])

  useEffect(() => {
    function handleKeyDown(event) {
      if (event.key !== 'Escape') return
      if (document.querySelectorAll('[role="dialog"][aria-modal="true"]').length > 1) {
        return
      }
      if (disabledRef.current) return
      closeRef.current?.()
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [])

  return (
    <div
      className="product-modal-backdrop"
      onMouseDown={event => {
        if (event.target === event.currentTarget && !closeDisabled) onClose()
      }}
    >
      <div
        className="product-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="product-modal-title"
        ref={dialog}
      >
        <header className="product-modal__head">
          <div>
            <p className="eyebrow">{eyebrow}</p>
            <h2
              id="product-modal-title"
              data-dialog-focus
              tabIndex={-1}
            >
              {title}
            </h2>
          </div>
          <button
            className="account-secondary product-modal__close"
            type="button"
            onClick={onClose}
            disabled={closeDisabled}
          >
            Fechar
          </button>
        </header>

        {showVariantsTab && (
          <div
            className="product-modal__tabs"
            role="tablist"
            aria-label="Cadastro do produto"
          >
            <button
              id="product-tab-product"
              type="button"
              role="tab"
              aria-selected={tab === 'product'}
              aria-controls="product-tabpanel-product"
              onClick={() => onTab('product')}
              disabled={closeDisabled}
            >
              Produto
            </button>
            <button
              id="product-tab-variants"
              type="button"
              role="tab"
              aria-selected={tab === 'variants'}
              aria-controls="product-tabpanel-variants"
              onClick={() => onTab('variants')}
              disabled={closeDisabled}
            >
              Variantes
            </button>
          </div>
        )}

        <div className="product-modal__body">
          {alert && <AuthAlert tone={alert.tone}>{alert.text}</AuthAlert>}

          <div
            id="product-tabpanel-product"
            role="tabpanel"
            aria-labelledby={showVariantsTab ? 'product-tab-product' : undefined}
            hidden={showVariantsTab && tab !== 'product'}
          >
            {productPanel}
          </div>
          {showVariantsTab && (
            <div
              id="product-tabpanel-variants"
              role="tabpanel"
              aria-labelledby="product-tab-variants"
              hidden={tab !== 'variants'}
            >
              {variantsPanel}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
