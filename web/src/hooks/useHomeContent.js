import { useEffect, useState } from 'react'
import { fetchHomeContent } from '../api/homeContent.js'
import { DEFAULT_HOME_CONTENT } from '../lib/homeContent.js'

export function useHomeContent(refreshKey) {
  const [state, setState] = useState({
    content: DEFAULT_HOME_CONTENT,
    status: 'idle',
  })

  useEffect(() => {
    if (refreshKey !== 'home') return undefined
    const controller = new AbortController()
    let active = true
    setState(current => ({ content: current.content, status: 'loading' }))

    fetchHomeContent({ signal: controller.signal }).then(
      result => {
        if (!active || controller.signal.aborted) return
        if (result.kind === 'ok') {
          setState({ content: result.content, status: 'success' })
          return
        }
        if (result.kind === 'aborted') return
        setState(current => ({ content: current.content, status: 'error' }))
      },
      () => {
        if (!active || controller.signal.aborted) return
        setState(current => ({ content: current.content, status: 'error' }))
      },
    )

    return () => {
      active = false
      controller.abort()
    }
  }, [refreshKey])

  return state
}
