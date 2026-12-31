import type { Evidence, Finding, Severity } from '../../api'

export const severityOrder: Severity[] = ['high', 'medium', 'low']

export function prioritizeFindings(findings: Finding[], prioritizedIds: string[] = []) {
  const positions = new Map(prioritizedIds.map((id, index) => [id, index]))
  return [...findings].sort((a, b) =>
    severityOrder.indexOf(a.severity) - severityOrder.indexOf(b.severity)
    || (positions.get(a.id) ?? prioritizedIds.length) - (positions.get(b.id) ?? prioritizedIds.length),
  )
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
  const located = Number(/^line (\d+)$/i.exec(evidence.locator)?.[1]) - 1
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
