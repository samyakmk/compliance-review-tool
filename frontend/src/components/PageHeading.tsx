import type { ReactNode } from 'react'

export function PageHeading({
  title,
  description,
  action,
}: {
  title: string
  description?: string
  action?: ReactNode
}) {
  return (
    <header className="mb-7 flex flex-wrap items-start justify-between gap-4">
      <div>
        <h1 className="page-title">{title}</h1>
        {description && <p className="mt-2 text-sm leading-6 text-muted">{description}</p>}
      </div>
      {action}
    </header>
  )
}
