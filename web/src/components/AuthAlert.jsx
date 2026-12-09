import { useEffect, useRef } from 'react'

export default function AuthAlert({ tone = 'error', autoFocus = false, children }) {
  const ref = useRef(null)

  useEffect(() => {
    if (autoFocus && children) ref.current?.focus()
  }, [autoFocus, children])

  if (!children) return null

  return (
    <p
      ref={ref}
      className={`auth-alert auth-alert--${tone}`}
      role={tone === 'error' ? 'alert' : 'status'}
      aria-live={tone === 'error' ? 'assertive' : 'polite'}
      tabIndex={autoFocus ? -1 : undefined}
    >
      {children}
    </p>
  )
}
