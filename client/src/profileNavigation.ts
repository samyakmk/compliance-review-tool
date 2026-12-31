import { BookOpen, ClipboardList, Send } from 'lucide-react'
import type { Role } from './api'

export const profileNavigation = {
  submitter: {
    name: 'Submitter',
    path: '/submit',
    label: 'Submission portal',
    description: 'Send a marketing asset for compliance review and track its progress.',
    icon: Send,
  },
  reviewer: {
    name: 'Reviewer',
    path: '/queue',
    label: 'Review queue',
    description: 'Inspect submitted assets, reference policies, and record decisions.',
    icon: ClipboardList,
  },
  policy_admin: {
    name: 'Policy Administrator',
    path: '/policies',
    label: 'Policy library',
    description: 'Browse example policies, approved claims, and product disclosures.',
    icon: BookOpen,
  },
}

export function profileTools(role: Role) {
  const tools = [profileNavigation[role]]
  if (role === 'reviewer') tools.push(profileNavigation.policy_admin)
  return tools
}

export function profileDestination(role: Role, requested?: unknown) {
  const home = profileNavigation[role].path
  if (typeof requested !== 'string') return home
  const path = requested.split(/[?#]/)[0]?.replace(/\/$/, '').toLowerCase()
  const submissionLink = /^\/reviews\/[^/\\]+$/.test(path ?? '')
  const availableTool = profileTools(role).some((tool) => tool.path === path)
  return availableTool || (submissionLink && role !== 'policy_admin') ? requested : home
}
