import { useCallback, useEffect, useRef, useState } from 'react'

const API_BASE = (import.meta.env?.VITE_API_URL || '').replace(/\/$/, '')
const DEFAULT_TIMEOUT_MS = 60000

export async function api(path, { method = 'GET', body, signal, timeoutMs = DEFAULT_TIMEOUT_MS } = {}) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(new Error('Request timed out.')), timeoutMs)
  const forwardAbort = () => controller.abort(signal.reason)
  if (signal) {
    if (signal.aborted) forwardAbort()
    else signal.addEventListener('abort', forwardAbort, { once: true })
  }
  let res
  try {
    res = await fetch(`${API_BASE}/api${path}`, {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    })
  } catch (err) {
    if (err?.name === 'AbortError') throw err
    if (controller.signal.aborted) {
      throw controller.signal.reason instanceof Error
        ? controller.signal.reason
        : new Error('Request timed out.')
    }
    throw new Error('Cannot reach the backend. Is it running?')
  } finally {
    clearTimeout(timer)
    if (signal) signal.removeEventListener('abort', forwardAbort)
  }
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const d = data?.detail
    const err = new Error(Array.isArray(d) ? d.map(e => `${e.loc.slice(1).join('.')}: ${e.msg}`).join('; ') : d || `Request failed (${res.status})`)
    err.status = res.status
    throw err
  }
  return data
}

export function useApi(path) {
  const [state, setState] = useState({ data: null, error: null, path: null })
  const reqId = useRef(0)
  const abortRef = useRef(null)
  const reload = useCallback(() => {
    if (!path) return
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    const id = ++reqId.current
    return api(path, { signal: controller.signal })
      .then(data => { if (reqId.current === id) setState({ data, error: null, path }) })
      .catch(e => {
        if (e?.name === 'AbortError') return
        if (reqId.current === id) setState({ data: null, error: e.message, path })
      })
  }, [path])
  useEffect(() => {
    reload()
    return () => { abortRef.current?.abort() }
  }, [reload])
  const fresh = state.path === path
  return { data: fresh ? state.data : null, error: fresh ? state.error : null, reload }
}

// Selected reviewer is a per-browser convenience; there is no authentication.
export const reviewer = {
  get: () => localStorage.getItem('reviewer') || 'R001',
  set: v => localStorage.setItem('reviewer', v),
}
