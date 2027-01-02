import { Badge, Button, Codicon, CopyButton, host, type PluginContext, usePluginI18n } from '@hermes/plugin-sdk'
import { useEffect, useId, useState } from 'react'

import { PlatformAppIcon } from './platform-app-icon'
import { platformResearchZh } from './platform-research-zh'

export interface Candidate {
  id: string
  revision: number
  name: string
  platform?: string
  reason: string
  status: string
  audience?: string
  metric?: string
  replaces?: string
  effort?: string
  trial_task: string
  researched?: string
  summary?: string
  summary_reviewed?: string
  summary_updated?: string
  summary_urls?: string[]
  research_stale?: boolean
  discovery_stale?: boolean
  research_requested?: boolean
  findings?: { type: string; url: string; text: string; day: string }[]
  unknowns?: string[]
  conclusion?: string
  review_on?: string
  awaiting_renewal?: boolean
  renewable?: boolean
  url: string
  capabilities: string[]
  source_url: string
}
type Panel = 'findings' | 'unknowns' | 'details'
type Finding = NonNullable<Candidate['findings']>[number]

export function usePlatformText() {
  const translate = usePluginI18n('operations')

  return (key: keyof typeof platformResearchZh | `status.${string}`, ...args: unknown[]) =>
    translate('platformResearch.' + key, ...args)
}

interface Props {
  candidates: Candidate[]
  onAccountsPage?: boolean
  disabled?: boolean
  change: (row: Candidate, action: string) => Promise<void>
}

interface CandidateProps extends Omit<Props, 'candidates'> {
  row: Candidate
}

function Source({ url }: { url: string }) {
  const t = usePlatformText()

  return (
    <div className="flex min-w-0 items-center gap-1 text-xs text-muted-foreground">
      <span className="truncate select-text" title={url}>
        {url}
      </span>
      <CopyButton appearance="icon" buttonSize="icon-xs" label={t('copy')} text={url} />
    </div>
  )
}

function Findings({ findings }: { findings: Finding[] }) {
  const t = usePlatformText()
  const [selected, setSelected] = useState<string>()
  const [showAll, setShowAll] = useState(false)
  const groups = new Map<string, Finding[]>()

  for (const fact of findings) {
    const group = groups.get(fact.type) ?? []
    group.push(fact)
    groups.set(fact.type, group)
  }

  const type = selected && groups.has(selected) ? selected : findings[0]?.type
  const facts = groups.get(type) ?? []

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {Array.from(groups, ([key, entries]) => (
          <Button
            aria-pressed={type === key}
            key={key}
            onClick={() => {
              setSelected(key)
              setShowAll(false)
            }}
            size="sm"
            variant={type === key ? 'secondary' : 'ghost'}
          >
            <span>{key}</span>
            <span className="tabular-nums text-muted-foreground">{entries.length}</span>
          </Button>
        ))}
      </div>
      <ol className="max-w-prose list-decimal space-y-3 pl-5 marker:text-muted-foreground">
        {(showAll ? facts : facts.slice(0, 3)).map((fact, index) => (
          <li key={index}>
            <p className="select-text">{fact.text}</p>
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <time className="shrink-0" dateTime={fact.day}>
                {fact.day}
              </time>
              <Source url={fact.url} />
            </div>
          </li>
        ))}
      </ol>
      {facts.length > 3 && (
        <Button aria-expanded={showAll} onClick={() => setShowAll(!showAll)} size="inline" variant="link">
          {showAll ? t('collapse') : t('remaining', facts.length - 3)}
        </Button>
      )}
    </div>
  )
}

function CandidateActions({ row, change, disabled, onAccountsPage }: CandidateProps) {
  const t = usePlatformText()
  const canRestore = ['ignored', 'ended'].includes(row.status)

  return (
    <fieldset className="flex min-w-0 flex-wrap items-center gap-2" disabled={disabled}>
      {row.status === 'candidate' ? (
        <Button onClick={() => void change(row, 'ignore')} variant="ghost">
          {t('ignore')}
        </Button>
      ) : (
        <Button onClick={() => void change(row, canRestore ? 'restore' : 'stop')} variant="ghost">
          {t(canRestore ? 'restore' : 'stop')}
        </Button>
      )}
      {['candidate', 'awaiting_login', 'trial'].includes(row.status) && (
        <Button disabled={row.research_requested} onClick={() => void change(row, 'research')} variant="outline">
          <Codicon name={row.research_requested ? 'clock' : 'search'} />
          {t(row.research_requested ? 'queued' : 'research')}
        </Button>
      )}
      {row.status === 'candidate' && <Button onClick={() => void change(row, 'enroll')}>{t('enroll')}</Button>}
      {row.status === 'trial' && (row.awaiting_renewal || row.renewable) && (
        <Button onClick={() => void change(row, 'renew')}>{t('renew')}</Button>
      )}
      {row.status === 'awaiting_login' && row.capabilities.includes('收件') && !onAccountsPage && (
        <Button onClick={() => host.navigate('/accounts')}>{t('login')}</Button>
      )}
      {row.status === 'awaiting_login' && !row.capabilities.includes('收件') && (
        <Button onClick={() => void change(row, 'manual')}>{t('manual')}</Button>
      )}
      {row.status === 'account_changed' && <Button onClick={() => void change(row, 'enroll')}>{t('confirm')}</Button>}
    </fieldset>
  )
}

interface CandidateDetailsProps {
  row: Candidate
  suggestion?: string
}

function useReaderText() {
  const t = usePlatformText()

  return (text: string) =>
    text
      .replaceAll('trial_subjects', t('subjects'))
      .replace(/口径待\s*analytics\s*定义/gi, t('metricPending'))
      .replace(/\banalytics\b/gi, t('analytics'))
}

function CandidateDetails({ row, suggestion }: CandidateDetailsProps) {
  const t = usePlatformText()
  const display = useReaderText()
  const sources = new Set(row.summary_urls)

  const entries = [
    ['summaryUpdated', row.summary_updated],
    ['summaryReviewed', row.summary_reviewed],
    ['conclusion', row.conclusion],
    ['reason', row.reason],
    ['suggestion', suggestion],
    ['replaces', row.replaces],
    ['capabilities', row.capabilities.join('、')]
  ] as const

  return (
    <dl className="space-y-3">
      {entries.map(
        ([key, value]) =>
          value && (
            <div key={key}>
              <dt className="text-xs text-muted-foreground">{t(key)}</dt>
              <dd className="max-w-prose select-text">{display(value)}</dd>
            </div>
          )
      )}
      {sources.size > 0 && (
        <div>
          <dt className="text-xs text-muted-foreground">{t('summarySources')}</dt>
          {Array.from(sources, url => (
            <dd key={url}>
              <Source url={url} />
            </dd>
          ))}
        </div>
      )}
      {row.discovery_stale && <div>
        <dt className="text-xs text-muted-foreground">{t('reason')}</dt>
        <dd>{t('originUnavailable')}</dd>
      </div>}
      {!row.discovery_stale && row.url && row.url !== row.source_url && !sources.has(row.url) && (
        <div>
          <dt className="text-xs text-muted-foreground">{t('platform')}</dt>
          <dd>
            <Source url={row.url} />
          </dd>
        </div>
      )}
      {row.source_url && !sources.has(row.source_url) && (
        <div>
          <dt className="text-xs text-muted-foreground">{t('source')}</dt>
          <dd>
            <Source url={row.source_url} />
          </dd>
        </div>
      )}
    </dl>
  )
}

function ResearchTakeaway({ row, suggestion, expanded }: CandidateDetailsProps & { expanded: boolean }) {
  const t = usePlatformText()
  const display = useReaderText()
  const excerpt = row.findings?.find(fact => fact.type === '实际内容') ?? row.findings?.[0]
  const label = row.summary ? t('summary') : excerpt ? t('excerpt') : t('reason')

  if (!row.summary && !excerpt && (row.research_stale || row.discovery_stale)) {
    return <p className="text-sm text-muted-foreground" role="status">{t('researchUnavailable')}</p>
  }

  return (
    <section aria-label={label} className="space-y-1.5 border-l-2 border-primary/50 pl-3">
      <h4 className="flex items-center gap-1.5 text-xs font-medium text-primary">
        <Codicon name="lightbulb" size={15} />
        {label}
        {!row.summary && row.researched && <span className="text-muted-foreground">{t('noSummary')}</span>}
      </h4>
      <p
        className={
          row.summary || expanded
            ? 'max-w-prose leading-6 select-text'
            : 'line-clamp-2 max-w-prose leading-6 select-text'
        }
      >
        {display(row.summary || excerpt?.text || row.reason || suggestion || '')}
      </p>
      {row.research_stale && <p className="text-xs text-muted-foreground" role="status">{t('researchUnavailable')}</p>}
    </section>
  )
}

function PlatformSummary(props: CandidateProps) {
  const { row } = props
  const t = usePlatformText()
  const display = useReaderText()
  const [panel, setPanel] = useState<Panel>()
  const id = useId()
  const facts = row.findings ?? []
  const gaps = row.unknowns ?? []

  const metrics = [
    ['audience', 'organization'],
    ['metric', 'graph'],
    ['effort', 'clock']
  ] as const

  const sections = [
    ['findings', facts.length],
    ['unknowns', gaps.length],
    ['details', undefined]
  ] as const

  const suggestion = row.trial_task
  const expanded = panel === 'details'
  const status = Object.hasOwn(platformResearchZh.status, row.status) ? t(`status.${row.status}`) : row.status

  return (
    <article
      aria-labelledby={id}
      className="min-w-0 space-y-4 rounded-xl border border-(--ui-stroke-secondary) bg-card p-4 text-sm leading-relaxed [overflow-wrap:anywhere]"
    >
      <header className="flex flex-wrap items-center gap-2">
        {row.platform && <PlatformAppIcon platform={row.platform} />}
        <h3 className="text-base font-semibold" id={id}>
          {row.name}
        </h3>
        <Badge variant={row.status === 'trial' ? 'success' : row.status === 'candidate' ? 'default' : 'muted'}>
          {status}
        </Badge>
        {row.researched && (
          <span className="ml-auto text-xs text-muted-foreground">
            {t('updated')} <time dateTime={row.researched}>{row.researched}</time>
          </span>
        )}
      </header>
      <ResearchTakeaway expanded={expanded} row={row} suggestion={suggestion} />
      <dl className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,13rem),1fr))] gap-x-5 gap-y-3">
        {metrics.map(
          ([key, icon]) =>
            row[key] && (
              <div className="min-w-0 space-y-1" key={key}>
                <dt className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <Codicon name={icon} size={14} />
                  {t(key)}
                </dt>
                <dd className={expanded ? 'select-text' : 'line-clamp-2 select-text'}>{display(row[key])}</dd>
              </div>
            )
        )}
      </dl>
      {row.status === 'trial' && <p className="text-xs text-muted-foreground">{t('trialLimit')}</p>}
      {row.review_on && (
        <p className="text-xs text-muted-foreground">
          {t('review')} {row.review_on}
        </p>
      )}
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          {sections.map(
            ([key, count]) =>
              count !== 0 && (
                <Button
                  aria-controls={panel === key ? id + '-panel' : undefined}
                  aria-expanded={panel === key}
                  key={key}
                  onClick={() => setPanel(panel === key ? undefined : key)}
                  size="inline"
                  variant={panel === key ? 'link' : 'text'}
                >
                  {t(key)}
                  {count !== undefined && <span className="tabular-nums">{count}</span>}
                  <Codicon name={panel === key ? 'chevron-up' : 'chevron-down'} size={14} />
                </Button>
              )
          )}
        </div>
        <CandidateActions {...props} />
      </div>
      {panel && (
        <div className="border-t border-(--ui-stroke-secondary) pt-4" id={id + '-panel'}>
          {panel === 'findings' && <Findings findings={facts} />}
          {panel === 'unknowns' && (
            <ul className="list-disc space-y-2 pl-5 select-text marker:text-muted-foreground">
              {gaps.map((gap, index) => (
                <li key={index}>{gap}</li>
              ))}
            </ul>
          )}
          {expanded && <CandidateDetails row={row} suggestion={suggestion} />}
        </div>
      )}
    </article>
  )
}

export function PlatformCandidates({ candidates, ...props }: Props) {
  const t = usePlatformText()

  if (!candidates.length) {
    return (
      <div className="flex flex-col items-center gap-2 rounded-xl bg-muted/30 px-4 py-10 text-center">
        <Codicon className="text-muted-foreground" name="globe" size={26} />
        <p className="text-sm font-medium">{t('empty')}</p>
        <p className="text-xs text-muted-foreground">{t('emptyHint')}</p>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {candidates.map(row => (
        <PlatformSummary key={row.id} row={row} {...props} />
      ))}
    </div>
  )
}

interface Listing {
  candidates: Candidate[]
  epoch: number
  active: boolean
}

export function AccountCandidates({ ctx }: { ctx: PluginContext }) {
  const t = usePlatformText()
  const [data, setData] = useState<Listing>()
  const [version, refresh] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    ctx
      .rest<Listing>('/operator/platforms')
      .then(value => {
        if (live) {
          setData(value)
        }
      })
      .catch(reason => {
        if (live) {
          setError(String(reason))
        }
      })

    return () => {
      live = false
    }
  }, [ctx, version])

  async function change(row: Candidate, action: string) {
    setBusy(true)
    setError('')

    try {
      await ctx.rest('/operator/platforms/' + row.id, {
        method: 'POST',
        body: { action, epoch: data?.epoch, revision: row.revision }
      })
      refresh(n => n + 1)
    } catch (reason) {
      setError(String(reason))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="mt-5 space-y-2">
      <h2 className="font-medium">{t('title')}</h2>
      <Button
        onClick={() => {
          setError('')
          refresh(n => n + 1)
        }}
        variant="link"
      >
        {t('refreshCandidates')}
      </Button>
      {error && <p role="alert">{error}</p>}
      {data && (
        <PlatformCandidates
          candidates={data.candidates}
          change={change}
          disabled={busy || !data.active}
          onAccountsPage
        />
      )}
    </section>
  )
}
