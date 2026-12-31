import { createContext, useContext, useState, type ReactNode } from 'react'
import type { Account } from '../api'
import { useResource } from '../useResource'

const storageKey = 'clearpath.demo-profile'

function savedProfile() {
  try {
    return typeof window === 'undefined' ? null : sessionStorage.getItem(storageKey)
  } catch {
    return null
  }
}

const SessionContext = createContext<{
  profileId: string | null
  account?: Account
  error?: unknown
  setProfile: (id: string | null) => void
}>({ profileId: null, setProfile: () => {} })

export function useSession() {
  return useContext(SessionContext)
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [profileId, setProfileId] = useState(savedProfile)
  const { data: account, error, refresh } = useResource<Account>(profileId, profileId ? '/api/auth/me' : null)

  function setProfile(id: string | null) {
    try {
      sessionStorage.removeItem('clearpath.account-token')
      if (id) sessionStorage.setItem(storageKey, id)
      else sessionStorage.removeItem(storageKey)
    } catch {
      // Keep profile selection usable when browser storage is unavailable.
    }
    if (id && id === profileId) refresh()
    setProfileId(id)
  }

  return (
    <SessionContext.Provider value={{ profileId, account, error, setProfile }}>
      {children}
    </SessionContext.Provider>
  )
}
