import {
  clearCsrfToken,
  ensureCsrfToken,
  requestJson,
} from './accounts.js'
import { HOME_CONTENT_FIELDS, HOME_CONTENT_KEYS } from '../lib/homeContent.js'

export const ENDPOINTS = {
  publicContent: '/api/content/home/',
  managementContent: '/api/management/content/home/',
}

const MAX_VERSION = 2147483647
const WHITESPACE_PATTERN = /\s/
const HTTPS_PREFIX_PATTERN = /^https:\/\//i
const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/
const ISO_DATE_PATTERN = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/
const MANAGEMENT_KEYS = [...HOME_CONTENT_KEYS, 'version', 'updated_at']
const KNOWN_FIELD_ERRORS = new Set([
  ...HOME_CONTENT_KEYS,
  'non_field_errors',
])

function hasExactKeys(value, keys) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const actual = Object.keys(value)
  return (
    actual.length === keys.length
    && keys.every(key => Object.hasOwn(value, key))
  )
}

function hasControl(value) {
  for (let index = 0; index < value.length; index += 1) {
    const code = value.charCodeAt(index)
    if (code < 32 || code === 127) return true
  }
  return false
}

function validUrl(value) {
  if (
    typeof value !== 'string'
    || !HTTPS_PREFIX_PATTERN.test(value)
    || WHITESPACE_PATTERN.test(value)
    || hasControl(value)
  ) {
    return false
  }
  try {
    const parsed = new URL(value)
    return Boolean(
      parsed.protocol === 'https:'
      && parsed.hostname
      && !parsed.username
      && !parsed.password
    )
  } catch {
    return false
  }
}

function validEmail(value) {
  return (
    typeof value === 'string'
    && value.length > 0
    && !WHITESPACE_PATTERN.test(value)
    && !hasControl(value)
    && EMAIL_PATTERN.test(value)
  )
}

function validField(field, value) {
  if (typeof value !== 'string') return false
  if (value.length === 0 || value.length > field.maxLength) return false
  if (hasControl(value)) return false
  if (value.trim() !== value) return false
  if (field.kind === 'url') return validUrl(value)
  if (field.kind === 'email') return validEmail(value)
  return true
}

function validContent(value, management) {
  const keys = management ? MANAGEMENT_KEYS : HOME_CONTENT_KEYS
  if (!hasExactKeys(value, keys)) return false
  for (const field of HOME_CONTENT_FIELDS) {
    if (!validField(field, value[field.key])) return false
  }
  if (management) {
    if (
      !Number.isInteger(value.version)
      || value.version < 0
      || value.version > MAX_VERSION
    ) {
      return false
    }
    if (
      value.updated_at !== null
      && !(
        typeof value.updated_at === 'string'
        && ISO_DATE_PATTERN.test(value.updated_at)
      )
    ) {
      return false
    }
  }
  return true
}

function fieldsOf(data) {
  const fields = data?.fields
  if (!fields || typeof fields !== 'object' || Array.isArray(fields)) {
    return null
  }
  const safe = {}
  for (const [name, messages] of Object.entries(fields)) {
    if (!KNOWN_FIELD_ERRORS.has(name) || !Array.isArray(messages)) continue
    const texts = messages.filter(message => typeof message === 'string')
    if (texts.length > 0) safe[name] = texts
  }
  return Object.keys(safe).length > 0 ? safe : null
}

function failure(result) {
  if (result.error) return { kind: result.error, status: 0 }
  const code = typeof result.data?.code === 'string' ? result.data.code : null
  const detail = typeof result.data?.detail === 'string'
    ? result.data.detail
    : null
  const fields = fieldsOf(result.data)

  if (result.status === 401) {
    return { kind: 'anonymous', status: 401, code, detail }
  }
  if (result.status === 403) {
    if (code === 'email_verification_required') {
      return { kind: 'verification_required', status: 403, code, detail }
    }
    if (code === 'account_inactive') {
      return { kind: 'inactive', status: 403, code, detail }
    }
    if (code === 'admin_access_denied') {
      return { kind: 'denied', status: 403, code, detail }
    }
    if (code === 'csrf_failed') {
      clearCsrfToken()
      return { kind: 'csrf', status: 403, code, detail }
    }
    return { kind: 'forbidden', status: 403, code, detail }
  }
  if (result.status === 400) {
    return fields
      ? { kind: 'validation', status: 400, code, detail, fields }
      : { kind: 'invalid', status: 400, code, detail }
  }
  if (result.status === 405) {
    return { kind: 'method', status: 405, code, detail }
  }
  if (result.status === 409) {
    return {
      kind: code === 'home_content_conflict' ? 'version_conflict' : 'conflict',
      status: 409,
      code,
      detail,
    }
  }
  if (result.status === 413) {
    return { kind: 'payload_too_large', status: 413, code, detail }
  }
  if (result.status === 415) {
    return { kind: 'unsupported_media_type', status: 415, code, detail }
  }
  if (result.status >= 500) {
    return { kind: 'uncertain', status: result.status, code, detail }
  }
  return { kind: 'http', status: result.status, code, detail }
}

function parseContent(result, management) {
  if (!result.ok) return failure(result)
  if (
    !hasExactKeys(result.data, ['content'])
    || !validContent(result.data.content, management)
  ) {
    return { kind: 'invalid_response', status: result.status }
  }
  return { kind: 'ok', status: result.status, content: result.data.content }
}

export async function fetchHomeContent({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.publicContent, { signal })
  return parseContent(result, false)
}

export async function fetchManagedHomeContent({ signal } = {}) {
  const result = await requestJson(ENDPOINTS.managementContent, { signal })
  return parseContent(result, true)
}

export async function updateManagedHomeContent(payload, { signal } = {}) {
  const csrf = await ensureCsrfToken()
  if (!csrf.ok) {
    return { kind: csrf.kind ?? 'network', status: csrf.status ?? 0 }
  }
  const result = await requestJson(ENDPOINTS.managementContent, {
    method: 'PATCH',
    body: payload,
    signal,
    headers: { 'X-CSRFToken': csrf.token },
  })
  return parseContent(result, true)
}
