import { BookOpen, ClipboardList, FileSearch, Send } from 'lucide-react'
import type { Role } from './api'

export const reviewWorkspacePath = '/reviews'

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
    description: 'Manage product guidance and publish compliance policy revisions.',
    icon: BookOpen,
  },
}

export function profileTools(role: Role) {
  if (role === 'reviewer') {
    return [
      profileNavigation.reviewer,
      { path: reviewWorkspacePath, label: 'Review workspace', icon: FileSearch },
      profileNavigation.policy_admin,
    ]
  }
  return [profileNavigation[role]]
}

export function profileDestination(role: Role, requested?: unknown) {
  const home = profileNavigation[role].path
  if (typeof requested !== 'string') return home
  const path = requested.split(/[?#]/)[0]?.replace(/\/$/, '').toLowerCase()
  const submissionLink = /^\/reviews\/[^/\\]+$/.test(path ?? '')
  const availableTool = profileTools(role).some((tool) => tool.path === path)
  return availableTool || (submissionLink && role !== 'policy_admin') ? requested : home
}
