const PRICE_MAX = '9999999999.99'

/** Normalize a Brazilian price input to the canonical "189.90" string. */
export function normalizePriceInput(raw) {
  let text = String(raw ?? '').trim()
  if (!text) return null
  if (text.startsWith('R$')) text = text.slice(2).trim()
  if (!text) throw new Error('Informe o preço no formato 189,90.')
  if (text.startsWith('-')) {
    throw new Error('O preço deve ser maior que zero.')
  }
  if (text.startsWith('+')) {
    throw new Error('Informe o preço sem sinal, no formato 189,90.')
  }

  let whole
  let fraction
  if (text.includes(',')) {
    const parts = text.split(',')
    if (parts.length !== 2) {
      throw new Error('Informe o preço no formato 189,90.')
    }
    const [rawWhole, rawFraction] = parts
    if (!/^(?:\d+|\d{1,3}(?:\.\d{3})+)$/.test(rawWhole)) {
      throw new Error('Informe o preço no formato 189,90.')
    }
    if (!/^\d{1,2}$/.test(rawFraction)) {
      throw new Error('Use no máximo duas casas decimais.')
    }
    whole = rawWhole.replace(/\./g, '')
    fraction = rawFraction
  } else {
    if (!/^\d+(?:\.\d+)?$/.test(text)) {
      throw new Error('Informe o preço no formato 189,90.')
    }
    const parts = text.split('.')
    if (parts.length > 2) {
      throw new Error('Informe o preço no formato 189,90.')
    }
    whole = parts[0]
    fraction = parts[1] ?? ''
    if (fraction.length > 2) {
      throw new Error('Use no máximo duas casas decimais.')
    }
  }

  whole = whole.replace(/^0+(?=\d)/, '') || '0'
  fraction = (fraction + '00').slice(0, 2)
  const canonical = `${whole}.${fraction}`
  if (canonical === '0.00') {
    throw new Error('O preço deve ser maior que zero.')
  }
  if (
    canonical.length > PRICE_MAX.length
    || (
      canonical.length === PRICE_MAX.length
      && canonical > PRICE_MAX
    )
  ) {
    throw new Error('O preço excede o limite de R$ 9.999.999.999,99.')
  }
  return canonical
}

/** Normalize the optional commercial limit. Empty means unlimited (null). */
export function normalizeLimitInput(raw) {
  const text = String(raw ?? '').trim()
  if (!text) return null
  if (!/^\d+$/.test(text)) {
    throw new Error('Informe um inteiro positivo ou deixe vazio.')
  }
  const value = Number(text)
  if (!Number.isSafeInteger(value) || value < 1 || value > 2 ** 31 - 1) {
    throw new Error('Informe um inteiro positivo ou deixe vazio.')
  }
  return value
}

function cents(value) {
  const [whole, fraction = ''] = String(value).split('.')
  return Number(whole) * 100 + Number((fraction + '00').slice(0, 2))
}

/** Preview-only percentage; the server is authoritative. */
export function previewDiscountPercent(basePrice, offerPrice) {
  const base = cents(basePrice)
  const offer = cents(offerPrice)
  if (!base || offer >= base) return null
  return (((base - offer) * 100) / base).toFixed(2)
}

function pad(value) {
  return String(value).padStart(2, '0')
}

export function toDateTimeLocal(iso) {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
    + `T${pad(date.getHours())}:${pad(date.getMinutes())}`
  )
}

export function fromDateTimeLocal(value) {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  return date.toISOString()
}
