import { useEffect, useState } from 'react'
import { fetchJson } from '../lib/api'

export interface ApiState<T> {
  data: T | null
  error: string | null
  loading: boolean
}

export function useApi<T = unknown>(url: string | null): ApiState<T> {
  const [state, setState] = useState<ApiState<T>>({ data: null, error: null, loading: !!url })

  useEffect(() => {
    if (!url) return
    let cancelled = false
    setState((s) => ({ ...s, loading: true, error: null }))
    fetchJson<T>(url)
      .then((data) => !cancelled && setState({ data, error: null, loading: false }))
      .catch((e: Error) => !cancelled && setState({ data: null, error: e.message, loading: false }))
    return () => {
      cancelled = true
    }
  }, [url])

  return state
}
