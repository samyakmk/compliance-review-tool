import type { ApprovedTerm, CatalogPolicy, CatalogProduct, Category, PolicyCatalog } from '../../api'
import { fieldName } from '../review/reviewDetails'

export const catalogEndpoint = '/api/policy-library'
export type CatalogKind = 'products' | 'policies'
export const productCategories: Record<Category, string> = {
  personal_loan: 'Personal loans',
  credit_card: 'Credit cards',
  mortgage_prequalification: 'Mortgage prequalification',
}

export const policyKinds = { regulatory: 'Regulatory requirement', internal: 'Internal policy' }
export const claimStatus = { approved: 'Approved claim', restricted: 'Restricted claim' }
export const organizationLabels = { internal_team: 'Internal teams', affiliate: 'Affiliates' }

export function catalogPath(kind: CatalogKind, revision: string, reference?: string, cited = false) {
  const params = new URLSearchParams({ record: kind, revision })
  if (reference) params.set('ref', reference)
  if (cited) params.set('cited', '1')
  return '/policies?' + params.toString()
}

export function formatTerm({ value, unit }: ApprovedTerm) {
  if (typeof value === 'number' && unit === 'basis_points') return `${value / 100}%`
  if (typeof value === 'number' && unit === 'USD') {
    return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(value)
  }
  if (typeof value === 'boolean') return value ? 'Yes' : 'No'
  if (typeof value === 'string') return value.replaceAll('_', ' ')
  return `${Array.isArray(value) ? value.join(', ') : value} ${unit.replaceAll('_', ' ')}`
}

export function productReferences(product: CatalogProduct) {
  return [
    ...Object.entries(product.terms).map(([key, term]) => ({
      key, group: 'products' as const, reference: 'term:' + key, title: fieldName(key), label: 'Product term',
      text: formatTerm(term), condition: '', searchText: [term.value, term.unit].join(' '),
    })),
    ...Object.entries(product.claims).map(([key, claim]) => ({
      key, group: 'claims' as const, reference: 'claim:' + key, title: fieldName(key),
      label: claimStatus[claim.status ?? 'approved'], status: claim.status ?? 'approved',
      text: claim.text, condition: claim.condition, searchText: '',
    })),
    ...Object.entries(product.disclosures).map(([key, disclosure]) => ({
      key, group: 'disclosures' as const, reference: 'disclosure:' + key, title: fieldName(key),
      label: 'Required disclosure', text: disclosure.text, condition: disclosure.condition, searchText: '',
    })),
  ]
}

export const libraryCategories = {
  all: 'All entries',
  products: 'Products & terms',
  claims: 'Marketing claims',
  disclosures: 'Disclosures',
  regulatory: 'Regulatory requirements',
  internal: 'Internal policies',
}

export type LibraryCategory = keyof typeof libraryCategories
type DirectoryEntry = {
  record: CatalogProduct | CatalogPolicy
  path: string
  title: string
  code: string
  description: string
  label: string
  restricted?: boolean
  retired?: boolean
}

export function matchingEntries(
  { products, policies }: PolicyCatalog,
  group: LibraryCategory,
  category: Category | '',
  status: 'approved' | 'restricted' | '',
  query: string,
): DirectoryEntry[] {
  const keywords = query.toLowerCase().trim().split(/\s+/).filter(Boolean)
  const matches = (...fields: string[]) => {
    const text = fields.join(' ').toLowerCase()
    return keywords.every((keyword) => text.includes(keyword))
  }
  const entries: DirectoryEntry[] = []
  for (const product of products) {
    if (category && category !== product.category) continue
    const productFields = [product.code, product.name, productCategories[product.category]]
    if ((group === 'all' || group === 'products') && matches(...productFields, 'Financial product')) {
      entries.push({
        record: product, path: catalogPath('products', product.id),
        title: product.name, code: product.code, label: 'Financial product',
        description: productCategories[product.category],
      })
    }
    if (group === 'all' && !keywords.length) continue
    for (const item of productReferences(product)) {
      if (group !== 'all' && item.group !== group) continue
      if (status && (!('status' in item) || item.status !== status)) continue
      if (!matches(...productFields, item.key, item.title, item.label, item.text, item.condition, item.searchText)) continue
      entries.push({
        record: product, path: catalogPath('products', product.id, item.reference),
        title: item.title, code: item.key, description: item.text,
        label: item.label, restricted: 'status' in item && item.status === 'restricted',
      })
    }
  }
  for (const policy of policies) {
    if (group !== 'all' && group !== policy.kind) continue
    if (category && policy.category && category !== policy.category) continue
    const label = policyKinds[policy.kind]
    if (!matches(policy.code, policy.title, policy.requirement, policy.source, label,
      policy.category ? productCategories[policy.category] : 'All products',
      policy.channel ? fieldName(policy.channel) : 'All channels',
      policy.organization_kind ? organizationLabels[policy.organization_kind] : 'All organizations',
      policy.active ? 'Active' : 'Retired')) continue
    entries.push({
      record: policy, path: catalogPath('policies', policy.id),
      title: policy.title, code: policy.code, description: policy.requirement, label, retired: !policy.active,
    })
  }
  return entries
}
