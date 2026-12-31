import { PageHeading } from '../components/PageHeading'

const policies = [
  {
    id: 'CLM-02',
    name: 'Approval claims',
    category: 'Compliance rule',
    product: 'Personal loans',
    guidance: 'Approval language must reflect eligibility and credit review.',
  },
  {
    id: 'DSC-01',
    name: 'Rate disclosures',
    category: 'Required disclosure',
    product: 'Personal loans',
    guidance: 'Show the approved rate qualification next to the advertised APR.',
  },
  {
    id: 'CLM-03',
    name: 'Rewards claims',
    category: 'Approved product term',
    product: 'Credit cards',
    guidance: 'Reference eligible purchases and the approved rewards terms.',
  },
  {
    id: 'DSC-04',
    name: 'Prequalification limits',
    category: 'Required disclosure',
    product: 'Mortgage prequalification',
    guidance: 'Describe prequalification as an estimate and disclose that it does not guarantee approval.',
  },
]

export function PolicyLibrary() {
  return (
    <div className="page">
      <PageHeading title="Policy library" description="Sample approved product terms, disclosures, and compliance rules." />
      <div className="panel overflow-x-auto">
        <table className="data-table min-w-[660px]">
          <thead>
            <tr>
              <th scope="col">Policy</th>
              <th scope="col">Category</th>
              <th scope="col">Product</th>
              <th scope="col">Guidance</th>
            </tr>
          </thead>
          <tbody>
            {policies.map((policy) => (
              <tr key={policy.id}>
                <td>
                  <span className="font-extrabold">{policy.name}</span>
                  <div className="mt-1 text-xs text-muted">{policy.id}</div>
                </td>
                <td>{policy.category}</td>
                <td>{policy.product}</td>
                <td>{policy.guidance}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
