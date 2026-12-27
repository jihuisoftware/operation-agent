import { Button, host, useValue } from '@hermes/plugin-sdk'

import { $loginNavigation, $loginRequest } from './login-state'
import { manualTarget } from './manual-site-session'
import { $workspaces, type OperationScope, ownerKey } from './workspace-state'

export interface DraftCounts {
  total: number
  oldest_day: string
  differences?: number
}

interface Site extends DraftCounts {
  site: string
  name: string
}

export interface DraftBacklog extends DraftCounts {
  sites: Site[]
}

function validSite(row: Site, day: string) {
  return row && /^manual-[0-9a-f]{32}$/.test(row.site) &&
    typeof row.name === 'string' && row.name.length > 0 && row.name.length <= 128 &&
    Number.isSafeInteger(row.total) && row.total > 0 &&
    /^\d{4}-\d{2}-\d{2}$/.test(row.oldest_day) && row.oldest_day < day
}

export function validDrafts(data: DraftBacklog | undefined, day: string) {
  if (data === undefined) {return true}

  if (!data || !Array.isArray(data.sites) || !data.sites.length) {return false}

  const ids = new Set<string>()
  let total = 0
  let differences = 0
  let oldest = day

  for (const row of data.sites) {
    if (!validSite(row, day) || ids.has(row.site)) {return false}

    ids.add(row.site)
    total += row.total
    const count = row.differences ?? 0

    if (!Number.isSafeInteger(count) || count < 0 || count > row.total) {return false}
    differences += count

    if (oldest > row.oldest_day) {oldest = row.oldest_day}
  }

  return data.total === total && data.oldest_day === oldest && (data.differences ?? 0) === differences
}

function OpenSite({ row, scope }: { row: Site; scope: OperationScope }) {
  const owner = useValue(host.state.requestOwner)
  const navigating = useValue($loginNavigation)
  const state = useValue($workspaces)[ownerKey(owner)]
  const catalog = state?.catalog
  const account = catalog?.businesses.find(b => b.id === scope.business_id)?.account
  const page = catalog?.accounts.find(a => a.id === account)?.manual_platforms?.find(p => p.id === row.site)

  if (!account || !page || state?.selected?.business_id !== scope.business_id || state.selected.topic_id !== scope.topic_id) {
    return null
  }

  const login = { ...owner, account_id: account }
  const active = manualTarget(login, row.site, page.url)

  if (!active) {return null}

  function open() {
    if (!page || !active || manualTarget(login, row.site, page.url)?.scope !== active.scope) {return}

    $loginRequest.set({
      id: crypto.randomUUID(), owner: login, platform: row.site, url: page.url,
      openOnly: true, showAssistant: true, draftScope: active.scope
    })
  }

  return <Button disabled={!!navigating} onClick={open} size="sm" variant="outline">打开本站草稿助手</Button>
}

export function CarryoverDrafts({ drafts, scope }: { drafts: DraftBacklog; scope: OperationScope }) {
  return (
    <section aria-label="网页草稿待核对" className="space-y-2">
      <h3 className="font-semibold">网页草稿（{drafts.total}）</h3>
      <p className="text-muted-foreground">
        仅显示近期核对过登录账号的站点。请先查看草稿箱和公开作品，再到「接管并管理草稿规则 → 查看填写记录」登记核对。不要重复填写。
        {!!drafts.differences && '公开页变化请到「查看公开页差异」逐条核实。同一次填写仅计一条。'}
      </p>
      <ol className="space-y-2">
        {drafts.sites.map(row => (
          <li className="flex flex-wrap items-center gap-2" key={row.site}>
            <span className="break-all">
              {row.name} · {row.total} 条{row.differences ? '（含公开页差异 ' + row.differences + ' 条）' : ''} · 最早 {row.oldest_day}
            </span>
            <OpenSite row={row} scope={scope} />
          </li>
        ))}
      </ol>
    </section>
  )
}
