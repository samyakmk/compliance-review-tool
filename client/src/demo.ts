export type Finding = {
  id: string
  severity: 'High' | 'Medium'
  title: string
  policy: string
  evidence: string
  correction: string
}

export type Submission = {
  id: string
  name: string
  product: string
  channel: string
  submitter: string
  owner: string
  due: string
  version: number
  status: 'Needs review' | 'Approved'
  filename: string
  headline: string
  copy: string
  action: string
  findings: Finding[]
}

export const submissions: Submission[] = [
  {
    id: 'CP-1048',
    name: 'Spring personal loan campaign',
    product: 'Personal loans',
    channel: 'Email',
    submitter: 'Growth Marketing',
    owner: 'Morgan Ellis',
    due: 'Mar 14',
    version: 1,
    status: 'Needs review',
    filename: 'spring-personal-loan.eml',
    headline: 'Make room for what’s next.',
    copy: 'Borrow up to $35,000 with rates from 6.99% APR. You’re guaranteed approval in minutes.',
    action: 'Check my rate',
    findings: [
      {
        id: 'F-01',
        severity: 'High',
        title: 'Unsupported approval guarantee',
        policy: 'CLM-02 · Approval claims',
        evidence: '“You’re guaranteed approval in minutes.”',
        correction: 'Make clear that approval is subject to eligibility and a credit review.',
      },
      {
        id: 'F-02',
        severity: 'Medium',
        title: 'APR qualification missing',
        policy: 'DSC-01 · Rate disclosures',
        evidence: '“Rates from 6.99% APR” appears without rate eligibility criteria.',
        correction: 'Place the approved rate qualification beside the APR claim.',
      },
    ],
  },
  {
    id: 'CP-1046',
    name: 'Everyday Rewards launch',
    product: 'Credit cards',
    channel: 'Paid social',
    submitter: 'Affiliate Marketing',
    owner: 'Alex Rivera',
    due: 'Mar 17',
    version: 1,
    status: 'Needs review',
    filename: 'everyday-rewards.txt',
    headline: 'Get a little more back.',
    copy: 'Earn 2% cash back on every purchase, with no exceptions.',
    action: 'Explore rewards',
    findings: [
      {
        id: 'F-01',
        severity: 'Medium',
        title: 'Rewards exclusions missing',
        policy: 'CLM-03 · Rewards claims',
        evidence: '“With no exceptions” conflicts with exclusions in the approved terms.',
        correction: 'Use “on eligible purchases” and link to the rewards terms.',
      },
    ],
  },
  {
    id: 'CP-1043',
    name: 'Find your first home',
    product: 'Mortgage prequalification',
    channel: 'Landing page',
    submitter: 'Lifecycle Marketing',
    owner: 'Morgan Ellis',
    due: 'Mar 18',
    version: 2,
    status: 'Approved',
    filename: 'first-home.txt',
    headline: 'Take the first step home.',
    copy: 'Find out how much you may qualify for. Prequalification is an estimate and does not guarantee loan approval.',
    action: 'See how it works',
    findings: [],
  },
]

export const featuredSubmission = submissions[0]!

export function reviewPath(submissionId: string) {
  return `/reviews/${submissionId}`
}

export const reviewSteps = [
  'Extract asset content',
  'Identify applicable policies',
  'Verify claims and product terms',
  'Check required disclosures',
  'Identify potentially misleading content',
  'Generate evidence-backed findings',
  'Prioritize findings and summarize',
]
