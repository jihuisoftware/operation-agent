import {
  Button,
  Codicon,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger
} from '@hermes/plugin-sdk'
import type { ReactNode } from 'react'

interface WorkTabsProps {
  label: string
  current: string
  tabs: readonly (readonly string[])[]
  select: (key: string) => void
  extra?: ReactNode
}

export function WorkTabs({ label, tabs, current, select, extra }: WorkTabsProps) {
  return (
    <nav
      aria-label={label}
      className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-(--ui-stroke-tertiary)"
    >
      {tabs.map(([key, title]) => (
        <div className={current === key ? 'border-b-2 border-primary pb-1.5' : 'pb-2'} key={key}>
          <Button
            aria-pressed={key === current}
            className={current === key ? 'text-primary' : ''}
            onClick={() => select(key)}
            size="sm"
            variant="ghost"
          >
            <span className="text-sm">{title}</span>
          </Button>
        </div>
      ))}
      {extra && <div className="ml-auto flex flex-wrap items-center gap-2 pb-2">{extra}</div>}
    </nav>
  )
}

interface ToolsProps {
  title: string
  items: readonly (readonly string[])[]
  select: (key: string) => void
  compact?: boolean
  current?: string
}

export function WorkTools({ title, items, current, select, compact }: ToolsProps) {
  const active = items.find(([key]) => key === current)
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button aria-label={active?.[1] || title} size="sm" variant={active ? 'secondary' : 'ghost'}>
          {compact && <Codicon className="@[26rem]:hidden" name="ellipsis"/>}
          <span className={compact ? 'hidden items-center gap-1 @[26rem]:inline-flex' : 'inline-flex items-center gap-1'}>
            {active?.[1] || title} <Codicon name="chevron-down" />
          </span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" aria-label={title}>
        {items.map(([key, name, icon]) => (
          <DropdownMenuItem key={key} onSelect={() => select(key)}>
            <Codicon name={icon} />
            {name}
            {key === current && <Codicon className="ml-auto" name="check" />}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
