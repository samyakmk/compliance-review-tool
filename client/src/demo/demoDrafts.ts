import { useEffect, useRef, useState } from 'react'
import { api, ApiError, type CatalogPolicy, type CatalogProduct, type Channel, type Credential } from '../api'

export const scenarios = {
  qualified: 'Qualified offer',
  mismatch: 'Conflicting claim',
  omission: 'Missing product disclosure',
  judgment: 'Needs reviewer judgment',
} as const
export type Scenario = keyof typeof scenarios

export type CampaignDraft = {
  title: string
  product_id: string
  channel: Channel
  audience: string
  purpose: string
  due_on: string
  creative: string
  scenario: Scenario
}

export type ProductDraft = Pick<CatalogProduct, 'code' | 'category' | 'name' | 'terms' | 'claims' | 'disclosures'>
export type PolicyDraft = Pick<CatalogPolicy, 'code' | 'title' | 'kind' | 'source' | 'requirement' | 'category' | 'channel' | 'organization_kind'>

export function useDemoDraft(credential: Credential | null) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>()
  const pending = useRef<AbortController | null>(null)
  useEffect(() => () => pending.current?.abort(), [])

  async function generate<T>(path: string, input: object, apply: (draft: T) => void) {
    if (!credential || !('demoProfile' in credential) || pending.current) return
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    setError(undefined)
    try {
      const draft = await api<T>(credential, '/api/demo/drafts/' + path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(input),
        signal: controller.signal,
      })
      if (!controller.signal.aborted) apply(draft)
    } catch (error) {
      if (!controller.signal.aborted) {
        const message = error instanceof ApiError && {
          502: 'OpenAI could not generate a usable draft. Try again.',
          503: 'Set OPENAI_API_KEY on the ClearPath server to generate drafts.',
          504: 'OpenAI took too long to generate the draft. Try again.',
        }[error.status as 502 | 503 | 504]
        setError(message ? new ApiError(422, message) : error)
      }
    } finally {
      pending.current = null
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  return { busy, error, generate }
}
