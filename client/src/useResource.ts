import { useEffect, useReducer, useState } from 'react'
import { api, ApiError, type Credential } from './api'

export function useResource<T>(credential: Credential | null, path: string | null, pollMs = 0, revision = 0) {
  const [generation, refresh] = useReducer((value: number) => value + 1, 0)
  const [state, setState] = useState<{
    credential: Credential | null
    path: string
    data?: T
    error?: unknown
  }>()
  const current = state?.credential === credential && state?.path === path ? state : undefined

  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined

    async function load(credential: Credential | null, path: string) {
      let retry = true
      try {
        const data = await api<T>(credential, path, { signal: controller.signal })
        if (!controller.signal.aborted) setState({ credential, path, data })
      } catch (error) {
        if (controller.signal.aborted) return
        const denied = error instanceof ApiError && [401, 403, 404].includes(error.status)
        retry = !denied
        setState((prior) => ({
          credential,
          path,
          data: !denied && prior?.credential === credential && prior.path === path ? prior.data : undefined,
          error,
        }))
      }
      if (retry && pollMs && !controller.signal.aborted) {
        timer = setTimeout(() => void load(credential, path), pollMs)
      }
    }

    void load(credential, path)
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [credential, path, generation, pollMs, revision])

  return { data: current?.data, error: current?.error, refresh }
}
