import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Codicon } from '@/components/ui/codicon'
import { SearchField } from '@/components/ui/search-field'
import { useContributions } from '@/contrib/react/use-contributions'
import { useI18n } from '@/i18n'
import { SESSION_SEARCH_FOCUS_EVENT } from '@/store/layout'
import { SIDEBAR_NAV_PREFS_AREA, type SidebarNavPrefsContribution } from '@/store/sidebar-nav'

interface Props {
  hasSessions: boolean
  query: string
  change: (value: string) => void
  children: ReactNode
}

/** Keep project and session search reachable when a workspace puts its own conversations first. */
export function HistoryDisclosure({ hasSessions, query, change, children }: Props) {
  const label = useContributions(SIDEBAR_NAV_PREFS_AREA)
    .map(item => (item.data as SidebarNavPrefsContribution | undefined)?.sessionListLabel)
    .find(value => typeof value === 'string' && value.trim())
  const [open, setOpen] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const { t } = useI18n()
  useEffect(() => {
    let frame: number | undefined
    const focus = () => {
      setOpen(true)
      frame = requestAnimationFrame(() => input.current?.focus({ preventScroll: true }))
    }
    window.addEventListener(SESSION_SEARCH_FOCUS_EVENT, focus)
    return () => {
      window.removeEventListener(SESSION_SEARCH_FOCUS_EVENT, focus)
      if (frame !== undefined) cancelAnimationFrame(frame)
    }
  }, [])
  return (
    <>
      {label && (
        <Button
          size="sm"
          className="shrink-0 justify-start text-muted-foreground"
          variant="ghost"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          <Codicon name={open ? 'chevron-down' : 'chevron-right'} />
          {label}
        </Button>
      )}
      {label && !open ? (
        <div className="flex-1" />
      ) : (
        <>
          {hasSessions && (
            <div className="shrink-0 px-2 pb-1 pt-1">
              <SearchField
                aria-label={t.sidebar.searchAria}
                inputRef={input}
                onChange={change}
                placeholder={t.sidebar.searchPlaceholder}
                value={query}
              />
            </div>
          )}
          {children}
        </>
      )}
    </>
  )
}
