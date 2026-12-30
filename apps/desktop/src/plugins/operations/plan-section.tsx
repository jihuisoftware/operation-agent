import { Codicon } from '@hermes/plugin-sdk'
import type { ReactNode } from 'react'

interface SectionProps {
  title: string
  icon: string
  hint?: string
  children: ReactNode
}

export function PlanSection({ title, icon, hint, children }: SectionProps) {
  return (
    <details className="group/settings min-w-0 border-t border-(--ui-stroke-tertiary)">
      <summary className="flex cursor-pointer list-none items-center gap-2 py-3 text-sm font-medium focus-visible:outline-primary">
        <Codicon className="text-primary" name={icon} />
        {title}
        {hint && <span className="ml-auto truncate text-xs font-normal text-muted-foreground">{hint}</span>}
        <Codicon
          className={(hint ? '' : 'ml-auto ') + 'text-muted-foreground group-open/settings:rotate-180'}
          name="chevron-down"
        />
      </summary>
      <div className="min-w-0 space-y-4 pb-4">{children}</div>
    </details>
  )
}
