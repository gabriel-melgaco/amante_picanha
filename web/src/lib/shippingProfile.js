export const SHIPPING_PROFILE_FIELDS = {
  shipping_weight_kg: {
    id: 'shipping-weight',
    label: 'Peso protegido (kg)',
    places: 3,
    max: '99999.999',
  },
  shipping_length_cm: {
    id: 'shipping-length',
    label: 'Comprimento protegido (cm)',
    places: 2,
    max: '999999.99',
  },
  shipping_width_cm: {
    id: 'shipping-width',
    label: 'Largura protegida (cm)',
    places: 2,
    max: '999999.99',
  },
  shipping_height_cm: {
    id: 'shipping-height',
    label: 'Altura protegida (cm)',
    places: 2,
    max: '999999.99',
  },
}

export const SHIPPING_FIELD_NAMES = Object.keys(SHIPPING_PROFILE_FIELDS)

export function validShippingValue(field, value) {
  if (value === null) return true
  if (typeof value !== 'string') return false
  const meta = SHIPPING_PROFILE_FIELDS[field]
  const pattern = new RegExp(`^(?:0|[1-9]\\d*)\\.\\d{${meta.places}}$`)
  if (!pattern.test(value)) return false
  if (/^0(?:\.0+)?$/.test(value)) return false
  if (value.length > meta.max.length) return false
  return value.length < meta.max.length || value <= meta.max
}

export function shippingValueToInput(value) {
  if (value === null || value === undefined) return ''
  return String(value).replace('.', ',')
}

export function parseShippingInput(field, raw) {
  const meta = SHIPPING_PROFILE_FIELDS[field]
  return parseDecimalInput(raw, {
    places: meta.places,
    max: meta.max,
  })
}

export function parseDecimalInput(raw, { places, max, allowZero = false }) {
  let text = String(raw ?? '').trim()
  if (!text) return null
  if (text.startsWith('-')) {
    throw new Error(
      allowZero
        ? 'O valor deve ser maior ou igual a zero.'
        : 'O valor deve ser maior que zero.',
    )
  }
  if (text.startsWith('+')) {
    throw new Error('Informe o valor sem sinal.')
  }
  if (/[^\d.,]/.test(text) || (text.match(/[.,]/g) ?? []).length > 1) {
    throw new Error(`Informe um decimal com até ${places} casas.`)
  }
  const [wholeRaw, fractionRaw = ''] = text.split(/[.,]/)
  if (!/^\d+$/.test(wholeRaw) || !/^\d*$/.test(fractionRaw)) {
    throw new Error(`Informe um decimal com até ${places} casas.`)
  }
  if (fractionRaw.length > places) {
    throw new Error(`Use no máximo ${places} casas decimais.`)
  }
  const whole = wholeRaw.replace(/^0+(?=\d)/, '') || '0'
  const fraction = fractionRaw.padEnd(places, '0')
  if (whole === '0' && /^0+$/.test(fraction) && !allowZero) {
    throw new Error('O valor deve ser maior que zero.')
  }
  const canonical = `${whole}.${fraction}`
  if (
    canonical.length > max.length
    || (
      canonical.length === max.length
      && canonical > max
    )
  ) {
    throw new Error('Valor acima do limite permitido.')
  }
  return canonical
}
