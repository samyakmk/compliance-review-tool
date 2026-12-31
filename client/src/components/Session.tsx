import { createContext, useContext, useState, type ReactNode } from 'react'
import type { Account, Credential } from '../api'
import { useResource } from '../useResource'

const storageKey = 'clearpath.demo-profile'

function savedCredential(): Credential | null {
  try {
    const demoProfile = typeof window === 'undefined' ? null : sessionStorage.getItem(storageKey)
    return demoProfile ? { demoProfile } : null
  } catch {
    return null
  }
}

const SessionContext = createContext<{
  credential: Credential | null
  account?: Account
  error?: unknown
  setCredential: (credential: Credential | null) => void
}>({ credential: null, setCredential: () => {} })

export function useSession() {
  return useContext(SessionContext)
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [credential, updateCredential] = useState(savedCredential)
  const { data: account, error } = useResource<Account>(credential, credential ? '/api/auth/me' : null)

  function setCredential(next: Credential | null) {
    try {
      sessionStorage.removeItem('clearpath.account-token')
      if (next && 'demoProfile' in next) sessionStorage.setItem(storageKey, next.demoProfile)
      else sessionStorage.removeItem(storageKey)
    } catch {
      // Keep profile selection usable when browser storage is unavailable.
    }
    updateCredential(next)
  }

  return (
    <SessionContext.Provider value={{ credential, account, error, setCredential }}>
      {children}
    </SessionContext.Provider>
  )
}
