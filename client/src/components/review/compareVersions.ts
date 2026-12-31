import type { Evidence, Finding } from '../../api'

const normalize = (text: string) => text.normalize('NFKC').toLowerCase().replace(/\s+/g, ' ').trim()

function references(finding: Finding) {
  return [finding.category, finding.policy_code, [...finding.product_refs].sort()]
}

export function compareFindings(before: Finding[], after: Finding[]) {
  const earlier = new Set(before)
  const newer = new Set(after)
  const persistent: { before: Finding; after: Finding }[] = []
  const matchBy = (keyFor: (finding: Finding) => string | undefined) => {
    function group(findings: Set<Finding>) {
      const groups = new Map<string, Finding[]>()
      for (const finding of findings) {
        const key = keyFor(finding)
        if (!key) continue
        const group = groups.get(key)
        if (group) group.push(finding)
        else groups.set(key, [finding])
      }
      return groups
    }

    const candidates = group(newer)
    for (const [key, findings] of group(earlier)) {
      const matching = candidates.get(key)
      const prior = findings.length === 1 ? findings[0] : undefined
      const next = matching?.length === 1 ? matching[0] : undefined
      if (!prior || !next) continue
      persistent.push({ before: prior, after: next })
      earlier.delete(prior)
      newer.delete(next)
    }
  }

  const quotes = (finding: Finding) => [...new Set(finding.evidence.map(({ quote }) => normalize(quote)))].sort()
  matchBy((finding) => JSON.stringify([references(finding), normalize(finding.title), quotes(finding)]))
  matchBy((finding) => finding.evidence.length ? JSON.stringify([references(finding), quotes(finding)]) : undefined)
  matchBy((finding) => JSON.stringify([references(finding), normalize(finding.title)]))
  matchBy((finding) => finding.category && finding.product_refs.length ? JSON.stringify(references(finding)) : undefined)

  return { resolved: [...earlier], persistent, added: [...newer] }
}

export function compareCopy(before: Evidence[], after: Evidence[]) {
  // Extraction limits each version to 500 blocks. LCS preserves reading order and
  // avoids marking all subsequent blocks as changed after an insertion.
  const blockKey = ({ page, quote }: Evidence) => JSON.stringify([
    page ?? null,
    quote.replace(/\s+/g, ' ').trim(),
  ])
  const oldKeys = before.map(blockKey)
  const newKeys = after.map(blockKey)
  const width = after.length + 1
  const lengths = new Uint16Array((before.length + 1) * width)
  const lengthAt = (i: number, j: number) => lengths[i * width + j] ?? 0
  for (let i = before.length - 1; i >= 0; i--) {
    for (let j = after.length - 1; j >= 0; j--) {
      lengths[i * width + j] = oldKeys[i] === newKeys[j] ? 1 + lengthAt(i + 1, j)
        : Math.max(lengthAt(i + 1, j), lengthAt(i, j + 1))
    }
  }

  const removed: Evidence[] = []
  const added: Evidence[] = []
  let i = 0
  let j = 0
  let oldBlock = before[i]
  let newBlock = after[j]
  while (oldBlock && newBlock) {
    if (oldKeys[i] === newKeys[j]) {
      i++
      j++
    } else if (lengthAt(i + 1, j) >= lengthAt(i, j + 1)) {
      removed.push(oldBlock)
      i++
    } else {
      added.push(newBlock)
      j++
    }
    oldBlock = before[i]
    newBlock = after[j]
  }
  return { removed: removed.concat(before.slice(i)), added: added.concat(after.slice(j)) }
}
