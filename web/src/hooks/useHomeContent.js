import { useCallback, useEffect, useRef, useState } from 'react'
import {
  fetchHomeContent,
  fetchManagedHomeContent,
  updateManagedHomeContent,
} from '../api/homeContent.js'
import {
  DEFAULT_HOME_CONTENT,
  HOME_CONTENT_KEYS,
} from '../lib/homeContent.js'

const RELOAD_RESULTS = new Set([
  'version_conflict',
  'network',
  'timeout',
  'uncertain',
])

function contentFrom(source) {
  return Object.fromEntries(
    HOME_CONTENT_KEYS.map(key => [key, source[key]]),
  )
}

export function useHomeContent(
  refreshKey,
  { canEdit = false, identity = null } = {},
) {
  const [state, setState] = useState({
    content: DEFAULT_HOME_CONTENT,
    status: 'idle',
    version: null,
    errorKind: null,
  })
  const [saving, setSaving] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])

  useEffect(() => {
    if (refreshKey !== 'home') return undefined
    const controller = new AbortController()
    let active = true
    setState(current => ({
      ...current,
      status: 'loading',
      version: null,
      errorKind: null,
    }))

    const loader = canEdit ? fetchManagedHomeContent : fetchHomeContent
    loader({ signal: controller.signal }).then(
      result => {
        if (!active || controller.signal.aborted) return
        if (result.kind === 'ok') {
          setState({
            content: contentFrom(result.content),
            status: 'success',
            version: canEdit ? result.content.version : null,
            errorKind: null,
          })
          return
        }
        if (result.kind === 'aborted') return
        setState(current => ({
          ...current,
          status: 'error',
          version: null,
          errorKind: result.kind ?? 'network',
        }))
      },
      () => {
        if (!active || controller.signal.aborted) return
        setState(current => ({
          ...current,
          status: 'error',
          version: null,
          errorKind: 'network',
        }))
      },
    )

    return () => {
      active = false
      controller.abort()
    }
  }, [refreshKey, canEdit, identity, attempt])

  const { version } = state
  const saveFields = useCallback(async changes => {
    if (version === null || saving) {
      return { kind: 'unavailable', status: 0 }
    }
    setSaving(true)
    let result
    try {
      result = await updateManagedHomeContent({
        expected_version: version,
        ...changes,
      })
    } catch {
      result = { kind: 'uncertain', status: 0 }
    }
    if (!mounted.current) return result

    if (result.kind === 'ok') {
      setState({
        content: contentFrom(result.content),
        status: 'success',
        version: result.content.version,
        errorKind: null,
      })
    } else if (RELOAD_RESULTS.has(result.kind)) {
      setAttempt(value => value + 1)
    }
    setSaving(false)
    return result
  }, [version, saving])

  const reload = useCallback(() => {
    setAttempt(value => value + 1)
  }, [])

  return { ...state, saving, saveFields, reload }
}
