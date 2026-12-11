export const UF_CODES = [
  'AC', 'AL', 'AP', 'AM', 'BA', 'CE', 'DF', 'ES', 'GO', 'MA', 'MT', 'MS',
  'MG', 'PA', 'PB', 'PR', 'PE', 'PI', 'RJ', 'RN', 'RS', 'RO', 'RR', 'SC',
  'SP', 'SE', 'TO',
]

const CPF_RE = /^[0-9]{11}$/
const CNPJ_RE = /^[0-9A-Z]{12}[0-9]{2}$/
const PHONE_RE = /^[0-9]+$/
const POSTAL_CODE_RE = /^[0-9]{8}$/

function text(value) {
  return typeof value === 'string' ? value.trim() : ''
}

export function normalizeCpf(value) {
  if (typeof value !== 'string') return ''
  return value.trim().replace(/[.-]/g, '')
}

export function normalizeCnpj(value) {
  if (typeof value !== 'string') return ''
  return value.trim().replace(/[.\-/]/g, '').toUpperCase()
}

export function normalizePhone(value) {
  if (typeof value !== 'string') return ''
  return value.trim().replace(/[().\- ]/g, '')
}

export function normalizePostalCode(value) {
  if (typeof value !== 'string') return ''
  return value.trim().replace(/-/g, '')
}

function cpfCheckDigits(base) {
  const digits = base.split('').map(Number)
  const first = (() => {
    const total = digits.reduce((sum, digit, index) => sum + digit * (10 - index), 0)
    return total % 11 < 2 ? 0 : 11 - (total % 11)
  })()
  const second = (() => {
    const total = [...digits, first].reduce(
      (sum, digit, index) => sum + digit * (11 - index),
      0,
    )
    return total % 11 < 2 ? 0 : 11 - (total % 11)
  })()
  return `${first}${second}`
}

function cnpjCheckDigits(base) {
  const values = base.split('').map(character => character.charCodeAt(0) - 48)
  const firstWeights = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
  const firstTotal = values.reduce(
    (sum, value, index) => sum + value * firstWeights[index],
    0,
  )
  const first = firstTotal % 11 < 2 ? 0 : 11 - (firstTotal % 11)
  const secondWeights = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
  const secondTotal = [...values, first].reduce(
    (sum, value, index) => sum + value * secondWeights[index],
    0,
  )
  const second = secondTotal % 11 < 2 ? 0 : 11 - (secondTotal % 11)
  return `${first}${second}`
}

export function cpfError(value) {
  const document = normalizeCpf(value)
  if (!document) return 'Informe o CPF.'
  if (!CPF_RE.test(document)) return 'CPF deve ter 11 dígitos.'
  if (new Set(document).size === 1) return 'CPF inválido.'
  if (document.slice(-2) !== cpfCheckDigits(document.slice(0, 9))) {
    return 'CPF inválido.'
  }
  return null
}

export function cnpjError(value) {
  const document = normalizeCnpj(value)
  if (!document) return 'Informe o CNPJ.'
  if (!CNPJ_RE.test(document)) {
    return 'CNPJ deve ter 12 caracteres alfanuméricos e 2 dígitos verificadores.'
  }
  if (new Set(document).size === 1) return 'CNPJ inválido.'
  if (document.slice(-2) !== cnpjCheckDigits(document.slice(0, 12))) {
    return 'CNPJ inválido.'
  }
  return null
}

export function phoneError(value) {
  const digits = normalizePhone(value)
  if (!digits) return 'Informe um telefone com DDD.'
  if (!PHONE_RE.test(digits) || ![10, 11].includes(digits.length)) {
    return 'Informe DDD e telefone, com 10 ou 11 dígitos.'
  }
  if (Number(digits.slice(0, 2)) < 11) return 'DDD inválido.'
  const subscriber = digits.slice(2)
  if (digits.length === 11 && subscriber[0] !== '9') {
    return 'Celular deve começar com 9 após o DDD.'
  }
  if (digits.length === 10 && !'2345'.includes(subscriber[0])) {
    return 'Telefone fixo inválido.'
  }
  return null
}

export function postalCodeError(value) {
  const postalCode = normalizePostalCode(value)
  if (!postalCode) return 'Informe o CEP.'
  if (!POSTAL_CODE_RE.test(postalCode)) return 'CEP deve ter 8 dígitos.'
  return null
}

export function stateError(value) {
  const state = text(value).toUpperCase()
  if (!state) return 'Selecione a UF.'
  if (!UF_CODES.includes(state)) return 'UF inválida.'
  return null
}

export function buildProfilePayload(personType, values) {
  const errors = {}
  const phone = normalizePhone(values.phone)
  const phoneMessage = phoneError(values.phone)
  if (phoneMessage) errors.phone = phoneMessage

  if (personType === 'PF') {
    const document = normalizeCpf(values.document)
    const documentMessage = cpfError(values.document)
    if (documentMessage) errors.document = documentMessage
    const fullName = text(values.full_name)
    if (!fullName) errors.full_name = 'Informe o nome completo.'

    if (Object.keys(errors).length > 0) return { payload: null, errors }
    return {
      payload: {
        person_type: 'PF',
        document,
        full_name: fullName,
        phone,
      },
      errors,
    }
  }

  if (personType !== 'PJ') {
    return { payload: null, errors: { person_type: 'Tipo de pessoa inválido.' } }
  }

  const document = normalizeCnpj(values.document)
  const documentMessage = cnpjError(values.document)
  if (documentMessage) errors.document = documentMessage
  const legalName = text(values.legal_name)
  const responsibleName = text(values.responsible_name)
  if (!legalName) errors.legal_name = 'Informe a razão social.'
  if (!responsibleName) errors.responsible_name = 'Informe o nome do responsável.'

  if (Object.keys(errors).length > 0) return { payload: null, errors }
  return {
    payload: {
      person_type: 'PJ',
      document,
      legal_name: legalName,
      trade_name: text(values.trade_name),
      responsible_name: responsibleName,
      phone,
    },
    errors,
  }
}

export function buildProfileEditPayload(personType, current, values) {
  const errors = {}
  const phone = normalizePhone(values.phone)
  const phoneMessage = phoneError(values.phone)
  if (phoneMessage) errors.phone = phoneMessage

  const fields = personType === 'PF'
    ? ['full_name']
    : ['legal_name', 'trade_name', 'responsible_name']
  const names = {}
  for (const field of fields) {
    const value = text(values[field])
    if (field !== 'trade_name' && !value) {
      errors[field] = field === 'full_name'
        ? 'Informe o nome completo.'
        : field === 'legal_name'
          ? 'Informe a razão social.'
          : 'Informe o nome do responsável.'
    }
    names[field] = value
  }

  if (Object.keys(errors).length > 0) return { payload: null, errors }

  const payload = {}
  for (const [field, value] of Object.entries(names)) {
    if (value !== (current[field] ?? '')) payload[field] = value
  }
  if (phone !== (current.phone ?? '')) payload.phone = phone
  return { payload, errors }
}

export function buildAddressPayload(values) {
  const errors = {}
  const noNumber = values.no_number === true
  const postalCode = normalizePostalCode(values.postal_code)
  const postalMessage = postalCodeError(values.postal_code)
  if (postalMessage) errors.postal_code = postalMessage

  const street = text(values.street)
  const district = text(values.district)
  const city = text(values.city)
  if (!street) errors.street = 'Informe o logradouro.'
  if (!district) errors.district = 'Informe o bairro.'
  if (!city) errors.city = 'Informe a cidade.'

  const number = noNumber ? '' : text(values.number)
  if (!noNumber && !number) {
    errors.number = 'Informe o número ou marque “Sem número”.'
  }

  const state = text(values.state).toUpperCase()
  const stateMessage = stateError(values.state)
  if (stateMessage) errors.state = stateMessage

  if (Object.keys(errors).length > 0) return { payload: null, errors }
  return {
    payload: {
      label: text(values.label),
      postal_code: postalCode,
      street,
      number,
      no_number: noNumber,
      complement: text(values.complement),
      district,
      city,
      state,
    },
    errors,
  }
}
