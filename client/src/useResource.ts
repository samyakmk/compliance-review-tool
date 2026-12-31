import { useEffect, useReducer, useState } from 'react'
import { api, ApiError } from './api'

export function useResource<T>(profileId: string | null, path: string | null, pollMs = 0, revision = 0) {
  const [generation, refresh] = useReducer((value: number) => value + 1, 0)
  const [state, setState] = useState<{
    profileId: string | null
    path: string
    data?: T
    error?: unknown
  }>()
  const current = state?.profileId === profileId && state?.path === path ? state : undefined

  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined

    async function load(profileId: string | null, path: string) {
      let retry = true
      try {
        const data = await api<T>(profileId, path, { signal: controller.signal })
        if (!controller.signal.aborted) setState({ profileId, path, data })
      } catch (error) {
        if (controller.signal.aborted) return
        const denied = error instanceof ApiError && [401, 403, 404].includes(error.status)
        retry = !denied
        setState((prior) => ({
          profileId,
          path,
          data: !denied && prior?.profileId === profileId && prior.path === path ? prior.data : undefined,
          error,
        }))
      }
      if (retry && pollMs && !controller.signal.aborted) {
        timer = setTimeout(() => void load(profileId, path), pollMs)
      }
    }

    void load(profileId, path)
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [profileId, path, generation, pollMs, revision])

  return { data: current?.data, error: current?.error, refresh }
}
