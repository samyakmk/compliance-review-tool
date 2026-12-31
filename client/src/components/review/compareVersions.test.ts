import { describe, expect, it } from 'vitest'
import type { Finding } from '../../api'
import { compareCopy, compareFindings } from './compareVersions'

function finding(id: string, title: string, quote: string, fields: Partial<Finding> = {}): Finding {
  return {
    id, title, severity: 'high', category: 'misleading_claim',
    policy_code: 'CLM-02', product_refs: [], reasoning: '', correction: '', uncertainty: null,
    evidence: [{ quote, locator: 'line 1' }], ...fields,
  }
}

describe('version comparison', () => {
  it('matches one finding per version and handles moved evidence and severity changes', () => {
    const prior = finding('a', 'APR qualification missing', 'From 6.99% APR', {
      category: 'disclosure', policy_code: 'DSC-01', product_refs: ['disclosure:rate-qualification'],
    })
    const later = {
      ...prior, id: 'b', title: 'Missing APR criteria', severity: 'medium' as const,
      evidence: [{ quote: 'From 6.99% APR', locator: 'line 7' }],
    }
    const resolved = finding('c', 'Unsupported approval guarantee', 'Guaranteed approval.')
    const added = finding('d', 'Unsupported loan limit', 'Borrow up to $70,000')
    expect(compareFindings([prior, resolved], [later, added])).toEqual({
      resolved: [resolved], persistent: [{ before: prior, after: later }], added: [added],
    })
  })

  it('leaves ambiguous matches unpaired and keeps added and removed copy in source order', () => {
    const first = finding('a', 'Unsupported guarantee', 'Guaranteed approval.')
    const second = finding('b', first.title, 'Guaranteed qualification.')
    const replacement = finding('c', first.title, 'Guaranteed loan.')
    expect(compareFindings([first, second], [replacement])).toEqual({
      resolved: [first, second], persistent: [], added: [replacement],
    })
    const headline = { quote: 'Check your rate', locator: 'line 2' }
    const change = { quote: 'Loans are subject to credit approval.', locator: 'line 2' }
    expect(compareCopy(
      [first.evidence[0]!, headline], [change, { ...headline, locator: 'line 3' }],
    )).toEqual({ removed: first.evidence, added: [change] })
  })

  it('ignores transcript wrapping while preserving substantive changes', () => {
    const before = [
      { quote: 'Make room for what’s next.', locator: 'page 1', page: 1 },
      { quote: 'Fixed APRs from 5.99%.', locator: 'page 1', page: 1 },
    ]
    const after = [
      { ...before[0]!, quote: 'Make room for\nwhat’s next.' },
      { ...before[1]!, quote: 'Fixed APRs from 6.99%.' },
    ]
    expect(compareCopy(before, after)).toEqual({ removed: [before[1]], added: [after[1]] })
  })
})
