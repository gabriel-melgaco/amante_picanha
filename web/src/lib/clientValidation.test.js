import { describe, expect, it } from 'vitest'
import {
  UF_CODES,
  buildAddressPayload,
  buildProfileEditPayload,
  buildProfilePayload,
  cnpjError,
  cpfError,
  normalizeCnpj,
  normalizeCpf,
  normalizePhone,
  normalizePostalCode,
  phoneError,
  postalCodeError,
  stateError,
} from './clientValidation.js'

const PF_VALUES = {
  document: '529.982.247-25',
  full_name: '  Ana Exemplo  ',
  phone: '(11) 91234-5678',
}

const PJ_VALUES = {
  document: '12.abc.345/01de-35',
  legal_name: '  Picanha Exemplo Ltda  ',
  trade_name: '  Amante Exemplo  ',
  responsible_name: '  Ana Exemplo  ',
  phone: '11 91234-5678',
}

const ADDRESS_VALUES = {
  label: '  Casa  ',
  postal_code: '01310-100',
  street: '  Avenida Exemplo  ',
  number: '  1000  ',
  no_number: false,
  complement: '  Apto 12  ',
  district: '  Centro  ',
  city: '  São Paulo  ',
  state: 'sp',
}

describe('document validation', () => {
  it('normalizes valid CPFs without dropping leading zeros', () => {
    expect(normalizeCpf('529.982.247-25')).toBe('52998224725')
    expect(normalizeCpf('012.345.678-90')).toBe('01234567890')
    expect(cpfError(' 012.345.678-90 ')).toBeNull()
  })

  it('rejects invalid CPFs', () => {
    for (const value of [
      '529.982.247-24',
      '111.111.111-11',
      '00000000000',
      '123.456.789-0',
      '123456789090',
      '123.456.789-0a',
      '529 982 247 25',
      '529/982/247-25',
      '',
    ]) {
      expect(cpfError(value)).not.toBeNull()
    }
  })

  it('accepts numeric and official alphanumeric CNPJs', () => {
    expect(normalizeCnpj('11.222.333/0001-81')).toBe('11222333000181')
    expect(normalizeCnpj('12.ABC.345/01DE-35')).toBe('12ABC34501DE35')
    expect(normalizeCnpj('AA345678/000A-29')).toBe('AA345678000A29')
    expect(cnpjError('12.abc.345/01de-35')).toBeNull()
    expect(cnpjError('12.345.678/000A-08')).toBeNull()
  })

  it('rejects invalid CNPJs without dropping letters', () => {
    for (const value of [
      '11.222.333/0001-80',
      '00000000000000',
      'AAAAAAAAAAAA00',
      '12.ABC.345/01DE-34',
      '12.ABC.345/01DE-3A',
      '12.ABC.345/01D!-35',
      '12ABC34501DE',
      '',
    ]) {
      expect(cnpjError(value)).not.toBeNull()
    }
  })
})

describe('phone, postal code and state validation', () => {
  it('accepts mobile and landline numbers with DDD', () => {
    expect(normalizePhone('(11) 91234-5678')).toBe('11912345678')
    expect(phoneError('(11) 91234-5678')).toBeNull()
    expect(phoneError('1132345678')).toBeNull()
    expect(phoneError('(21) 3234-5678')).toBeNull()
  })

  it('rejects invalid phone shapes', () => {
    for (const value of [
      '',
      '1032345678',
      '10912345678',
      '1191234567',
      '119123456789',
      '1165554444',
      '1191234567a',
      '+5511912345678',
    ]) {
      expect(phoneError(value)).not.toBeNull()
    }
  })

  it('normalizes eight-digit postal codes and rejects the rest', () => {
    expect(normalizePostalCode('01310-100')).toBe('01310100')
    expect(postalCodeError('01310100')).toBeNull()
    for (const value of ['0131010', '013101000', '01310-10A', '01310.100', '']) {
      expect(postalCodeError(value)).not.toBeNull()
    }
  })

  it('covers the 27 federative units', () => {
    expect(UF_CODES).toHaveLength(27)
    expect(new Set(UF_CODES).size).toBe(27)
    expect(stateError('sp')).toBeNull()
    expect(stateError('XX')).not.toBeNull()
    expect(stateError('')).not.toBeNull()
  })
})

describe('profile payloads', () => {
  it('builds a PF payload with canonical document and trimmed names', () => {
    expect(buildProfilePayload('PF', PF_VALUES)).toEqual({
      payload: {
        person_type: 'PF',
        document: '52998224725',
        full_name: 'Ana Exemplo',
        phone: '11912345678',
      },
      errors: {},
    })
  })

  it('builds a PJ payload preserving the alphanumeric CNPJ', () => {
    expect(buildProfilePayload('PJ', PJ_VALUES)).toEqual({
      payload: {
        person_type: 'PJ',
        document: '12ABC34501DE35',
        legal_name: 'Picanha Exemplo Ltda',
        trade_name: 'Amante Exemplo',
        responsible_name: 'Ana Exemplo',
        phone: '11912345678',
      },
      errors: {},
    })
  })

  it('accepts an empty trade name and reports field errors together', () => {
    const result = buildProfilePayload('PJ', {
      ...PJ_VALUES,
      document: '12.ABC.345/01DE-34',
      legal_name: '   ',
      trade_name: '',
      responsible_name: '',
      phone: '',
    })

    expect(result.payload).toBeNull()
    expect(Object.keys(result.errors).sort()).toEqual([
      'document',
      'legal_name',
      'phone',
      'responsible_name',
    ])
  })

  it('builds a PATCH with only changed editable fields', () => {
    const profile = {
      person_type: 'PF',
      full_name: 'Ana Exemplo',
      phone: '11912345678',
    }

    expect(buildProfileEditPayload('PF', profile, {
      full_name: 'Ana Exemplo',
      phone: '(11) 3234-5678',
    })).toEqual({
      payload: { phone: '1132345678' },
      errors: {},
    })

    expect(buildProfileEditPayload('PF', profile, {
      full_name: 'Ana Exemplo',
      phone: '11912345678',
    })).toEqual({ payload: {}, errors: {} })
  })

  it('never includes identity or owner keys in a PATCH', () => {
    const result = buildProfileEditPayload('PJ', {
      person_type: 'PJ',
      legal_name: 'Razão Antiga',
      trade_name: '',
      responsible_name: 'Ana',
      phone: '11912345678',
    }, {
      legal_name: 'Razão Nova',
      trade_name: '',
      responsible_name: 'Ana',
      phone: '11912345678',
    })

    expect(result.payload).toEqual({ legal_name: 'Razão Nova' })
    expect(Object.keys(result.payload)).not.toEqual(
      expect.arrayContaining(['person_type', 'document', 'user_id', 'profile_id']),
    )
  })
})

describe('address payloads', () => {
  it('builds a complete manual address with normalized CEP and UF', () => {
    expect(buildAddressPayload(ADDRESS_VALUES)).toEqual({
      payload: {
        label: 'Casa',
        postal_code: '01310100',
        street: 'Avenida Exemplo',
        number: '1000',
        no_number: false,
        complement: 'Apto 12',
        district: 'Centro',
        city: 'São Paulo',
        state: 'SP',
      },
      errors: {},
    })
  })

  it('requires an empty number when no_number is selected', () => {
    expect(buildAddressPayload({
      ...ADDRESS_VALUES,
      number: '1000',
      no_number: true,
    })).toEqual({
      payload: expect.objectContaining({ number: '', no_number: true }),
      errors: {},
    })
  })

  it('reports manual validation errors without an external CEP lookup', () => {
    const result = buildAddressPayload({
      label: '',
      postal_code: '0131010',
      street: '',
      number: '',
      no_number: false,
      complement: '',
      district: '',
      city: '',
      state: 'XX',
    })

    expect(result.payload).toBeNull()
    expect(Object.keys(result.errors).sort()).toEqual([
      'city',
      'district',
      'number',
      'postal_code',
      'state',
      'street',
    ])
  })

  it('does not require a label or complement', () => {
    const result = buildAddressPayload({
      ...ADDRESS_VALUES,
      label: '',
      complement: '',
    })

    expect(result.errors).toEqual({})
    expect(result.payload).toMatchObject({ label: '', complement: '' })
  })
})
