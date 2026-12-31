import type { Evidence, Execution, Finding, PolicySnapshot, ProductSnapshot, Severity } from '../../api'

export const severityOrder: Severity[] = ['high', 'medium', 'low']

export function prioritizeFindings(findings: Finding[], prioritizedIds: string[] = [], policies: Record<string, PolicySnapshot> = {}) {
  const positions = new Map(prioritizedIds.map((id, index) => [id, index]))
  const regulatory = (finding: Finding) => finding.policy_code !== null && policies[finding.policy_code]?.kind === 'regulatory'
  return [...findings].sort((a, b) =>
    Number(regulatory(b)) - Number(regulatory(a))
    || severityOrder.indexOf(a.severity) - severityOrder.indexOf(b.severity)
    || (positions.get(a.id) ?? prioritizedIds.length) - (positions.get(b.id) ?? prioritizedIds.length),
  )
}

const verifyCitedRequirements = 'Use the cited requirements to verify'

export function findingSuggestion(finding: Finding, { run, product }: {
  run: Pick<Execution['run'], 'summary' | 'policies'>
  product: Pick<ProductSnapshot, 'disclosures'>
}) {
  const needsRerun = run.summary?.regulatory_blockers === undefined
    && Object.values(run.policies).some(({ kind }) => kind === 'regulatory')
  const correction = needsRerun ? '' : finding.correction
  const approvedWording = new Set<string>()
  if (finding.category === 'disclosure') {
    for (const reference of finding.product_refs) {
      if (!reference.startsWith('disclosure:')) continue
      const wording = product.disclosures[reference.slice('disclosure:'.length)]?.text
      if (wording && !correction.includes(wording)) approvedWording.add(wording)
    }
  }
  return {
    correction: approvedWording.size > 0 && correction.startsWith(verifyCitedRequirements) ? '' : correction,
    approvedWording: Array.from(approvedWording),
    verificationNote: needsRerun ? 'Rerun checks to verify any correction against current regulatory requirements.' : undefined,
  }
}

function changeSuggestion(finding: Finding, product: ProductSnapshot) {
  if (!finding.correction.startsWith(verifyCitedRequirements)) return finding.correction
  const disclosureKey = finding.product_refs.find((ref) => ref.startsWith('disclosure:'))?.split(':')[1]
  const wording = disclosureKey ? product.disclosures[disclosureKey] : undefined
  if (finding.category === 'disclosure' && wording) {
    return `Add or correct the applicable qualification. Approved wording: “${wording.text}”`
  }
  if (finding.category === 'misleading_claim') {
    return `Revise or remove the quoted claim. ${finding.reasoning}`
  }
  return `Address the issue in the cited material. ${finding.reasoning}`
}

export function draftChangeRequest(execution: Execution) {
  const dismissed = new Set(execution.dismissed_finding_ids)
  const reviews = new Map(execution.assessments.map((item) => [item.target, item]))
  const { findings, run, product } = execution
  const ordered = prioritizeFindings(findings, run.summary?.prioritized_finding_ids, run.policies)
  const lines = ordered.filter((finding) => !dismissed.has(finding.id) &&
    reviews.get(`policy:${finding.policy_code}`)?.judgment !== 'cleared').map((finding) => {
    const reviewed = reviews.get(`finding:${finding.id}`)
    const evidence = finding.evidence[0]
    const quote = evidence?.quote.trim().replace(/\s+/g, ' ').slice(0, 180)
    const location = evidence ? ` (${evidence.locator}${quote ? `, “${quote}”` : ''})` : ''
    const change = reviewed?.correction || changeSuggestion(finding, product)
    return `- ${finding.title}${location}. ${change}`
  })
  for (const review of reviews.values()) {
    if (review.target.startsWith('manual:') && review.judgment === 'issue') {
      lines.push(`- ${review.correction}`)
    }
  }
  return lines.slice(0, 8).join('\n').slice(0, 3800)
}

export function textLines(text: string) {
  // Match the line boundaries used by Python's splitlines() during extraction.
  // eslint-disable-next-line no-control-regex
  const lines = text.split(/\r\n|[\n\r\v\f\u001c-\u001e\u0085\u2028\u2029]/)
  if (lines.at(-1) === '') lines.pop()
  return lines
}

export function evidenceLine(lines: string[], evidence: Evidence) {
  const normalize = (text: string) => text.normalize('NFKC').toLowerCase().replace(/\s+/g, ' ').trim()
  const quote = normalize(evidence.quote)
  if (!quote) return undefined
  const located = Number(/^(?:File \d+ · )?line (\d+)$/i.exec(evidence.locator)?.[1]) - 1
  if (lines[located] !== undefined && normalize(lines[located]).includes(quote)) return located
  const first = lines.findIndex((line) => normalize(line).includes(quote))
  if (first >= 0 && !lines.slice(first + 1).some((line) => normalize(line).includes(quote))) return first
}

export function evidencePage(evidence: Evidence) {
  const page = evidence.page ?? Number(/^page (\d+)\b/i.exec(evidence.locator)?.[1])
  if (Number.isSafeInteger(page) && page > 0) return page
}

export function fieldName(key: string) {
  const label = key.replace(/[_-]+/g, ' ')
    .replace(/\b(?:apr|pdf|url|id)\b/g, (word) => word.toUpperCase())
    .replace(/\bsha256\b/g, 'SHA-256')
  return label.charAt(0).toUpperCase() + label.slice(1)
}

export function formatTimestamp(value: string) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
}
