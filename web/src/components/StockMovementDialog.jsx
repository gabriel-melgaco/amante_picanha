import { useEffect, useRef, useState } from 'react'
import {
  fetchMovements,
  newOperationId,
  recordMovement,
} from '../api/managementProducts.js'
import AuthAlert from './AuthAlert.jsx'
import FormField from './FormField.jsx'
import { adminErrorMessage, fieldText } from './managementMessages.js'

const TYPE_LABELS = {
  in: 'Entrada',
  out: 'Saída',
  adjust: 'Ajuste',
}

function signed(value) {
  return value > 0 ? `+${value}` : String(value)
}

export default function StockMovementDialog({
  productId,
  variant,
  initialTab = 'move',
  onClose,
  onChanged,
  onMessage,
}) {
  const [tab, setTab] = useState(initialTab)
  const [type, setType] = useState('in')
  const [quantity, setQuantity] = useState('1')
  const [target, setTarget] = useState(String(variant.stock_quantity))
  const [reason, setReason] = useState('')
  const [errors, setErrors] = useState({})
  const [pending, setPending] = useState(false)
  const [alert, setAlert] = useState(null)
  const [uncertain, setUncertain] = useState(false)
  const operation = useRef(newOperationId())
  const dialog = useRef(null)
  const mounted = useRef(true)

  const [historyPage, setHistoryPage] = useState(1)
  const [historyAttempt, setHistoryAttempt] = useState(0)
  const [history, setHistory] = useState({
    status: 'idle',
    movements: [],
    count: 0,
    pages: 0,
    error: null,
  })

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useEffect(() => {
    dialog.current?.querySelector('input, select, textarea, button')?.focus()
    document.body.classList.add('dialog-open')
    return () => { document.body.classList.remove('dialog-open') }
  }, [])

  useEffect(() => {
    function handleKeyDown(event) {
      if (event.key === 'Escape' && !pending) onClose()
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [pending, onClose])

  useEffect(() => {
    if (tab !== 'history') return undefined
    const controller = new AbortController()
    setHistory(current => ({ ...current, status: 'loading', error: null }))
    fetchMovements(productId, variant.id, {
      page: historyPage,
      pageSize: 10,
      signal: controller.signal,
    }).then(
      result => {
        if (!mounted.current || controller.signal.aborted) return
        if (result.kind === 'ok') {
          setHistory({
            status: 'ready',
            movements: result.movements,
            count: result.count,
            pages: result.pages,
            error: null,
          })
          return
        }
        if (result.kind === 'aborted') return
        setHistory(current => ({
          ...current,
          status: 'error',
          error: result,
        }))
      },
      () => {
        if (!mounted.current || controller.signal.aborted) return
        setHistory(current => ({
          ...current,
          status: 'error',
          error: { kind: 'network' },
        }))
      },
    )
    return () => controller.abort()
  }, [tab, historyPage, historyAttempt, productId, variant.id])

  const previous = variant.stock_quantity
  const quantityNumber = quantity.trim() === '' ? null : Number(quantity)
  const targetNumber = target.trim() === '' ? null : Number(target)
  let delta = null
  if (type === 'in' && Number.isInteger(quantityNumber)) delta = quantityNumber
  if (type === 'out' && Number.isInteger(quantityNumber)) delta = -quantityNumber
  if (type === 'adjust' && Number.isInteger(targetNumber)) {
    delta = targetNumber - previous
  }
  const estimated = delta === null ? null : previous + delta

  function changeType(event) {
    setType(event.target.value)
    setErrors({})
    setAlert(null)
    setUncertain(false)
  }

  function validate() {
    const next = {}
    if (type === 'adjust') {
      if (
        targetNumber === null
        || !Number.isInteger(targetNumber)
        || targetNumber < 0
      ) {
        next.target_balance = 'Informe um saldo inteiro não negativo.'
      } else if (targetNumber === previous) {
        next.target_balance = 'O saldo informado já confere.'
      }
    } else if (
      quantityNumber === null
      || !Number.isInteger(quantityNumber)
      || quantityNumber < 1
    ) {
      next.quantity = 'Informe um inteiro positivo.'
    } else if (type === 'out' && quantityNumber > previous) {
      next.quantity = `Saldo insuficiente (disponível: ${previous}).`
    }
    if (!reason.trim()) next.reason = 'Informe o motivo do movimento.'
    return next
  }

  async function submit(event) {
    event.preventDefault()
    if (pending) return
    const next = validate()
    if (Object.keys(next).length) {
      setErrors(next)
      setAlert(null)
      return
    }

    const payload = {
      type,
      reason: reason.trim(),
      operation_id: operation.current,
    }
    if (type === 'adjust') payload.target_balance = targetNumber
    else payload.quantity = quantityNumber

    setPending(true)
    setErrors({})
    setAlert(null)
    let result
    try {
      result = await recordMovement(productId, variant.id, payload)
    } catch {
      result = { kind: 'uncertain', status: 0 }
    }
    if (!mounted.current) return
    setPending(false)

    if (result.kind === 'ok') {
      setUncertain(false)
      onChanged()
      onMessage({
        tone: 'success',
        text: result.replayed
          ? 'Movimento confirmado: a operação já havia sido registrada.'
          : 'Movimento de estoque registrado.',
      })
      onClose()
      return
    }
    if (result.kind === 'aborted') return
    if (result.kind === 'validation') {
      setErrors(result.fields ?? {})
      if (result.fields?.operation_id) operation.current = newOperationId()
      setAlert({ tone: 'error', text: result.detail || 'Dados inválidos.' })
      return
    }
    if (result.kind === 'insufficient_stock') {
      setErrors({
        quantity: `Saldo insuficiente (disponível: ${result.available ?? previous}).`,
      })
      setAlert({
        tone: 'error',
        text: result.detail || 'Saldo insuficiente para esta saída.',
      })
      return
    }
    if (result.kind === 'operation_conflict') {
      operation.current = newOperationId()
      setUncertain(false)
      setAlert({
        tone: 'error',
        text: 'Esta operação já foi usada com outros dados. Revise e envie de novo.',
      })
      return
    }
    if (
      result.kind === 'uncertain'
      || result.kind === 'network'
      || result.kind === 'timeout'
    ) {
      setUncertain(true)
      setAlert({
        tone: 'error',
        text:
          'Não foi possível confirmar o movimento. Ele pode ter sido '
          + 'registrado. Não reenviamos automaticamente; use “Verificar '
          + 'novamente” para consultar a mesma operação.',
      })
      return
    }
    setAlert({
      tone: 'error',
      text: adminErrorMessage(result.kind),
    })
  }

  function retryHistory() {
    setHistoryAttempt(value => value + 1)
  }

  return (
    <div
      className="stock-dialog-backdrop"
      onMouseDown={event => {
        if (event.target === event.currentTarget && !pending) onClose()
      }}
    >
      <div
        className="stock-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="stock-dialog-title"
        ref={dialog}
      >
        <header className="stock-dialog__head">
          <div>
            <p className="eyebrow">Estoque</p>
            <h2 id="stock-dialog-title">
              {variant.sku} · {variant.label}
            </h2>
            <p className="field-hint">
              Saldo atual: <strong>{previous}</strong>
            </p>
          </div>
          <button
            className="stock-dialog__close"
            type="button"
            aria-label="Fechar movimento de estoque"
            onClick={onClose}
            disabled={pending}
          >
            ×
          </button>
        </header>

        <div className="stock-dialog__tabs" role="tablist" aria-label="Estoque da variante">
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'move'}
            onClick={() => setTab('move')}
          >
            Novo movimento
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'history'}
            onClick={() => setTab('history')}
          >
            Histórico
          </button>
        </div>

        {tab === 'move' ? (
          <form className="stock-dialog__body account-form" onSubmit={submit} noValidate>
            <div className="field-row">
              <FormField
                id="stock-type"
                label="Tipo"
                as="select"
                value={type}
                onChange={changeType}
                disabled={pending}
              >
                <option value="in">Entrada</option>
                <option value="out">Saída</option>
                <option value="adjust">Ajuste por contagem</option>
              </FormField>
              {type === 'adjust' ? (
                <FormField
                  id="stock-target"
                  label="Saldo contado"
                  type="number"
                  min="0"
                  step="1"
                  inputMode="numeric"
                  value={target}
                  onChange={event => setTarget(event.target.value)}
                  error={fieldText(errors.target_balance)}
                  disabled={pending}
                />
              ) : (
                <FormField
                  id="stock-quantity"
                  label="Quantidade"
                  type="number"
                  min="1"
                  step="1"
                  inputMode="numeric"
                  value={quantity}
                  onChange={event => setQuantity(event.target.value)}
                  error={fieldText(errors.quantity)}
                  disabled={pending}
                />
              )}
            </div>

            <FormField
              id="stock-reason"
              label="Motivo"
              as="textarea"
              rows="2"
              maxLength="500"
              value={reason}
              onChange={event => setReason(event.target.value)}
              error={fieldText(errors.reason)}
              hint="Obrigatório. O histórico não pode ser alterado depois."
              disabled={pending}
            />

            <dl className="stock-preview" aria-live="polite">
              <div>
                <dt>Saldo anterior</dt>
                <dd>{previous}</dd>
              </div>
              <div>
                <dt>Delta</dt>
                <dd>{delta === null ? '—' : signed(delta)}</dd>
              </div>
              <div>
                <dt>Saldo estimado</dt>
                <dd className={estimated !== null && estimated < 0 ? 'is-invalid' : undefined}>
                  {estimated === null ? '—' : estimated}
                </dd>
              </div>
            </dl>

            {alert && <AuthAlert tone={alert.tone}>{alert.text}</AuthAlert>}

            <div className="stock-dialog__foot">
              <button
                className="account-secondary"
                type="button"
                onClick={onClose}
                disabled={pending}
              >
                Cancelar
              </button>
              <button className="account-submit" type="submit" disabled={pending}>
                {pending
                  ? 'Registrando…'
                  : uncertain
                    ? 'Verificar novamente'
                    : 'Registrar movimento'}
              </button>
            </div>
          </form>
        ) : (
          <div className="stock-dialog__body" role="tabpanel">
            {history.status === 'loading' && (
              <p className="account-pending" role="status">Carregando histórico…</p>
            )}
            {history.status === 'error' && (
              <>
                <AuthAlert tone="error">
                  {adminErrorMessage(history.error?.kind)}
                </AuthAlert>
                <button className="account-secondary" type="button" onClick={retryHistory}>
                  Tentar de novo
                </button>
              </>
            )}
            {history.status === 'ready' && history.movements.length === 0 && (
              <p className="account-pending">Nenhum movimento registrado.</p>
            )}
            {history.status === 'ready' && history.movements.length > 0 && (
              <>
                <div className="stock-history-wrap">
                  <table className="stock-history">
                    <caption className="field-hint">
                      {history.count} movimento(s) · página {historyPage} de {history.pages}
                    </caption>
                    <thead>
                      <tr>
                        <th scope="col">Data</th>
                        <th scope="col">Tipo</th>
                        <th scope="col">Qtd.</th>
                        <th scope="col">Delta</th>
                        <th scope="col">Anterior</th>
                        <th scope="col">Saldo</th>
                        <th scope="col">Motivo</th>
                      </tr>
                    </thead>
                    <tbody>
                      {history.movements.map(movement => (
                        <tr key={movement.id}>
                          <td>{new Date(movement.created_at).toLocaleString('pt-BR')}</td>
                          <td>{TYPE_LABELS[movement.type]}</td>
                          <td>{movement.quantity}</td>
                          <td>{signed(movement.delta)}</td>
                          <td>{movement.previous_balance}</td>
                          <td>{movement.resulting_balance}</td>
                          <td>{movement.reason}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="pagination">
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => setHistoryPage(value => Math.max(1, value - 1))}
                    disabled={historyPage <= 1}
                  >
                    Anterior
                  </button>
                  <span>Página {historyPage} de {history.pages}</span>
                  <button
                    className="account-secondary"
                    type="button"
                    onClick={() => setHistoryPage(value => value + 1)}
                    disabled={historyPage >= history.pages}
                  >
                    Próxima
                  </button>
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
