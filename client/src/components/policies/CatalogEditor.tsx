import { Plus, Trash2 } from 'lucide-react'
import { useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, type ApprovedTerm, type CatalogPolicy, type CatalogProduct, type CatalogRevision, type Credential } from '../../api'
import { RequestError } from '../RequestError'
import { channelNames } from '../ReviewStatus'
import { catalogEndpoint, type CatalogKind, organizationLabels, policyKinds, productCategories } from './catalog'

const codePattern = '[A-Za-z0-9_\\-]+'
const termTypes = {
  text: 'Text', integer: 'Integer', boolean: 'Yes or no', texts: 'Text list', integers: 'Integer list',
}
type TermType = keyof typeof termTypes
type Row = { id: string; key: string }
type ProductRow = Row & { term?: ApprovedTerm; text?: string; condition?: string; status?: 'approved' | 'restricted' }
type ProductGroup = 'terms' | 'claims' | 'disclosures'

const productGroups = {
  terms: { title: 'Approved product terms', item: 'term' },
  claims: { title: 'Marketing claims', item: 'claim' },
  disclosures: { title: 'Required disclosures', item: 'disclosure' },
} as const

function valueOf(form: FormData, name: string) {
  return String(form.get(name) ?? '').trim()
}

function optionalValue(form: FormData, name: string) {
  return valueOf(form, name) || null
}

function termType(value: ApprovedTerm['value'] | undefined): TermType {
  if (Array.isArray(value)) return typeof value[0] === 'number' ? 'integers' : 'texts'
  if (typeof value === 'number') return 'integer'
  if (typeof value === 'boolean') return 'boolean'
  return 'text'
}

function parseTerm(type: string, value: string, key: string): ApprovedTerm['value'] {
  if (type === 'text') return value
  if (type === 'boolean') return value === 'true'
  if (type === 'integer' && /^-?\d+$/.test(value) && Number.isSafeInteger(Number(value))) return Number(value)
  if (type === 'texts' || type === 'integers') {
    let parsed: unknown
    try { parsed = JSON.parse(value) } catch { /* Report the field error below. */ }
    if (Array.isArray(parsed) && parsed.length > 0) {
      if (type === 'texts' && parsed.every((item): item is string => typeof item === 'string' && !!item.trim())) return parsed
      if (type === 'integers' && parsed.every((item): item is number => Number.isSafeInteger(item))) return parsed
    }
  }
  throw new ApiError(422, `Enter a valid ${termTypes[type as TermType].toLowerCase()} value for ${key}.`)
}

function initialRows(product?: CatalogProduct): Record<ProductGroup, ProductRow[]> {
  return {
    terms: Object.entries(product?.terms ?? {}).map(([key, term]) => ({ id: key, key, term })),
    claims: Object.entries(product?.claims ?? {}).map(([key, copy]) => ({ id: key, key, ...copy })),
    disclosures: Object.entries(product?.disclosures ?? {}).map(([key, copy]) => ({ id: key, key, ...copy })),
  }
}

function productEntries(form: FormData, group: ProductGroup, rows: ProductRow[]) {
  const keys = new Set<string>()
  return Object.fromEntries(rows.map(({ id }) => {
    const name = `${group}-${id}`
    const key = valueOf(form, name + '-key')
    if (keys.has(key)) throw new ApiError(422, `Use a unique key for each entry in ${productGroups[group].title.toLowerCase()}.`)
    keys.add(key)
    if (group === 'terms') {
      return [key, {
        value: parseTerm(valueOf(form, name + '-type'), valueOf(form, name + '-value'), key),
        unit: valueOf(form, name + '-unit'),
      }]
    }
    return [key, {
      text: valueOf(form, name + '-text'),
      condition: valueOf(form, name + '-condition'),
      ...(group === 'claims' ? { status: valueOf(form, name + '-status') } : {}),
    }]
  }))
}

type EditorProps = {
  credential: Credential
  onPublished: (revision: CatalogRevision) => void
  cancelPath: string
}

export function ProductEditor({ record, ...props }: EditorProps & { record?: CatalogProduct }) {
  const [rows, setRows] = useState(() => initialRows(record))
  function changeRows(group: ProductGroup, update: (items: ProductRow[]) => ProductRow[]) {
    setRows((current) => ({ ...current, [group]: update(current[group]) }))
  }
  return (
    <PublishForm {...props} kind="products" title={record ? 'Update product' : 'New product'} payload={(form) => ({
      expected_revision: record?.revision ?? 0,
      code: valueOf(form, 'code'),
      category: record?.category ?? valueOf(form, 'category'),
      name: valueOf(form, 'name'),
      terms: productEntries(form, 'terms', rows.terms),
      claims: productEntries(form, 'claims', rows.claims),
      disclosures: productEntries(form, 'disclosures', rows.disclosures),
    })}>
      <div className="grid gap-4 md:grid-cols-3">
        <label className="field-label">Product name
          <input className="field" name="name" defaultValue={record?.name ?? ''} maxLength={160} required />
        </label>
        <CodeField name="Product code" code={record?.code} />
        <SelectField label="Product category" name="category" choices={productCategories}
          value={record?.category} disabled={!!record} />
      </div>
      {(Object.keys(productGroups) as ProductGroup[]).map((group) => {
        const { title, item } = productGroups[group]
        return (
          <section key={group} aria-labelledby={group + '-heading'} className="space-y-3 border-t border-line pt-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 id={group + '-heading'} className="text-base font-extrabold">{title}</h3>
              <button className="button button-compact" type="button"
                onClick={() => changeRows(group, (current) => [...current, { id: crypto.randomUUID(), key: '' }])}>
                <Plus size={14} aria-hidden="true" /> Add {item}
              </button>
            </div>
            {!rows[group].length && <p className="text-sm text-muted">No {group} in this draft.</p>}
            {rows[group].map((row, index) => (
              <fieldset key={row.id} className="space-y-3 rounded-lg border border-line p-3 sm:p-4">
                <legend className="px-1 text-xs font-extrabold text-muted">{row.key || `New ${item} ${index + 1}`}</legend>
                <div className="flex flex-wrap items-end justify-between gap-3">
                  <label className="field-label min-w-0 flex-1">{item.charAt(0).toUpperCase() + item.slice(1)} key
                    <input className="field" name={`${group}-${row.id}-key`} defaultValue={row.key} required
                      maxLength={80} pattern={codePattern} title="Use letters, digits, hyphens, or underscores." />
                  </label>
                  <button type="button" className="button button-compact" aria-label={`Remove ${row.key || item + ' ' + (index + 1)}`}
                    onClick={() => changeRows(group, (current) => current.filter(({ id }) => id !== row.id))}>
                    <Trash2 size={14} aria-hidden="true" /> Remove
                  </button>
                </div>
                {group === 'terms' ? <TermFields name={`${group}-${row.id}`} term={row.term} /> : (
                  <CopyFields name={`${group}-${row.id}`} row={row} group={group} />
                )}
              </fieldset>
            ))}
          </section>
        )
      })}
    </PublishForm>
  )
}

function TermFields({ name, term }: { name: string; term?: ApprovedTerm }) {
  const initialType = termType(term?.value)
  const [type, setType] = useState(initialType)
  const initialValue = type === initialType && term ? (Array.isArray(term.value) ? JSON.stringify(term.value) : String(term.value)) : ''
  return (
    <div className="grid gap-3 md:grid-cols-3">
      <label className="field-label">Value type
        <select className="field" name={name + '-type'} value={type} onChange={(event) => setType(event.target.value as TermType)}>
          {Object.entries(termTypes).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
      </label>
      <label className="field-label">Value
        {type === 'boolean' ? (
          <select key={type} className="field" name={name + '-value'} defaultValue={initialValue || 'true'}>
            <option value="true">Yes</option><option value="false">No</option>
          </select>
        ) : <input key={type} className="field" name={name + '-value'} defaultValue={initialValue} required
          inputMode={type === 'integer' ? 'numeric' : undefined}
          placeholder={type === 'integers' ? '[24, 36]' : type === 'texts' ? '["first", "second"]' : undefined} />}
        {(type === 'integers' || type === 'texts') && <span className="mt-1 block text-xs font-medium text-muted">Use a JSON array, as in the example.</span>}
      </label>
      <label className="field-label">Unit
        <input className="field" name={name + '-unit'} defaultValue={term?.unit ?? ''} required maxLength={160} />
        <span className="mt-1 block text-xs font-medium text-muted">For rates, enter basis_points. 699 equals 6.99%.</span>
      </label>
    </div>
  )
}

function CopyFields({ name, row, group }: { name: string; row: ProductRow; group: 'claims' | 'disclosures' }) {
  return (
    <div className="grid gap-3">
      {group === 'claims' && <SelectField label="Claim status" name={name + '-status'}
        value={row.status ?? 'approved'} choices={{ approved: 'Approved', restricted: 'Restricted' }} />}
      <label className="field-label">{group === 'claims' ? 'Claim text' : 'Disclosure text'}
        <textarea className="field" name={name + '-text'} defaultValue={row.text ?? ''} required rows={2} maxLength={4000} />
      </label>
      <label className="field-label">{group === 'claims' ? 'Conditions or restriction' : 'When disclosure is required'}
        <textarea className="field" name={name + '-condition'} defaultValue={row.condition ?? ''} required rows={2} maxLength={4000} />
      </label>
    </div>
  )
}

export function PolicyEditor({ record, ...props }: EditorProps & { record?: CatalogPolicy }) {
  return (
    <PublishForm {...props} kind="policies" title={record ? 'New policy revision' : 'New policy'} payload={(form) => ({
      expected_revision: record?.revision ?? 0,
      code: valueOf(form, 'code'),
      title: valueOf(form, 'title'),
      kind: valueOf(form, 'kind'),
      requirement: valueOf(form, 'requirement'),
      source: valueOf(form, 'source'),
      category: optionalValue(form, 'category'),
      channel: optionalValue(form, 'channel'),
      organization_kind: optionalValue(form, 'organization_kind'),
    })}>
      <div className="grid gap-4 md:grid-cols-3">
        <label className="field-label">Policy title
          <input className="field" name="title" defaultValue={record?.title ?? ''} required maxLength={160} />
        </label>
        <CodeField name="Policy code" code={record?.code} />
        <SelectField label="Policy type" name="kind" choices={policyKinds} value={record?.kind} />
      </div>
      <label className="field-label">Requirement
        <textarea className="field" name="requirement" defaultValue={record?.requirement ?? ''} required rows={5} maxLength={4000} />
      </label>
      <label className="field-label">Source
        <input className="field" name="source" defaultValue={record?.source ?? ''} required maxLength={255} />
      </label>
      <section aria-labelledby="policy-scope">
        <h3 id="policy-scope" className="mb-3 text-base font-extrabold">Applies to</h3>
        <div className="grid gap-4 md:grid-cols-3">
          <SelectField label="Product category" name="category" choices={productCategories}
            value={record?.category ?? ''} all="All products" />
          <SelectField label="Channel" name="channel" choices={channelNames} value={record?.channel ?? ''} all="All channels" />
          <SelectField label="Organization" name="organization_kind" choices={organizationLabels}
            value={record?.organization_kind ?? ''} all="All organizations" />
        </div>
      </section>
    </PublishForm>
  )
}

function CodeField({ name, code }: { name: string; code?: string }) {
  return (
    <label className="field-label">{name}
      <input className="field read-only:bg-canvas" name="code" readOnly={!!code} defaultValue={code ?? ''}
        maxLength={80} required pattern={codePattern} title="Use letters, digits, hyphens, or underscores." />
    </label>
  )
}

function SelectField({ label, name, choices, value, all, disabled }: {
  label: string; name: string; choices: Record<string, string>; value?: string; all?: string; disabled?: boolean
}) {
  return (
    <label className="field-label">{label}
      <select className="field disabled:bg-canvas" name={name} defaultValue={value} disabled={disabled}>
        {all && <option value="">{all}</option>}
        {Object.entries(choices).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select>
    </label>
  )
}

function PublishForm({ kind, title, credential, onPublished, cancelPath, payload, children }: EditorProps & {
  kind: CatalogKind; title: string; payload: (form: FormData) => object; children: ReactNode
}) {
  const [error, setError] = useState<unknown>()
  const [saving, setSaving] = useState(false)
  const inFlight = useRef(false)
  async function publish(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (inFlight.current) return
    inFlight.current = true
    setSaving(true)
    setError(undefined)
    try {
      const result = await api<CatalogRevision>(credential, `${catalogEndpoint}/${kind}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload(new FormData(event.currentTarget))),
      })
      onPublished(result)
    } catch (error) {
      setError(error)
    } finally {
      inFlight.current = false
      setSaving(false)
    }
  }
  return (
    <form className="panel p-4 sm:p-6" onSubmit={(event) => void publish(event)}>
      <h2 className="text-xl font-extrabold tracking-tight">{title}</h2>
      <p className="mt-1 text-sm text-muted">Publishing takes effect for reviews queued after publication.</p>
      <fieldset disabled={saving} className="mt-5 space-y-5">
        {children}
        {error !== undefined && <RequestError error={error} />}
        <div className="flex flex-wrap gap-2 border-t border-line pt-4">
          <button className="button button-primary" type="submit">{saving ? 'Publishing…' : 'Publish revision'}</button>
          {!saving && <Link className="button" to={cancelPath}>Cancel</Link>}
        </div>
      </fieldset>
    </form>
  )
}
