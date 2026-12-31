import { describe, expect, it } from 'vitest'
import type { Finding, PolicySnapshot } from '../../api'
import { evidenceLine, evidencePage, prioritizeFindings, textLines } from './reviewDetails'

function finding(id: string, severity: Finding['severity']): Finding {
  return { id, severity, category: null, title: id, reasoning: '', correction: '', evidence: [], policy_code: null, product_refs: [], uncertainty: null }
}

describe('review navigation', () => {
  it('keeps severity primary and uses the recorded priority to break ties', () => {
    const findings = [finding('low', 'low'), finding('first', 'high'), finding('second', 'high')]
    expect(prioritizeFindings(findings, ['low', 'second']).map(({ id }) => id)).toEqual(['second', 'first', 'low'])
    expect(findings[0]?.id).toBe('low')
  })

  it('places regulatory findings above more severe internal findings', () => {
    const regulation: PolicySnapshot = {
      kind: 'regulatory', revision: 1, revision_id: 'revision', title: 'Disclosure',
      requirement: 'Required disclosure.', source: 'Test',
    }
    const findings = [finding('internal', 'high'), { ...finding('regulatory', 'low'), policy_code: 'REG' }]
    expect(prioritizeFindings(findings, ['internal'], { REG: regulation }).map(({ id }) => id))
      .toEqual(['regulatory', 'internal'])
  })

  it('locates repeated copy by its stored line across empty lines and line endings', () => {
    const lines = textLines('Sample offer\r\n\r\nSample offer\n')
    expect(lines).toEqual(['Sample offer', '', 'Sample offer'])
    expect(evidenceLine(lines, { quote: 'sample offer', locator: 'line 3' })).toBe(2)
    expect(evidenceLine(lines, { quote: 'Sample offer', locator: '' })).toBeUndefined()
  })

  it('finds a uniquely matching quote and handles current and older PDF locators', () => {
    expect(evidenceLine(['Details', 'Approved terms apply'], { quote: 'Approved terms', locator: 'line 1' })).toBe(1)
    expect(evidencePage({ quote: 'Details', locator: 'page 3, visual block 1', page: 3 })).toBe(3)
    expect(evidencePage({ quote: 'Details', locator: 'page 2, text line 1' })).toBe(2)
    expect(evidencePage({ quote: 'Details', locator: 'line 1' })).toBeUndefined()
  })
})
