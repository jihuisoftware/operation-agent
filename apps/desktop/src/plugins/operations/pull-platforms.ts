import { host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { map } from 'nanostores'
import { useEffect, useState } from 'react'

import { $loginStatusRevision, type PlatformLogins } from './login-state'
import { weiboOrigin } from './manual-platforms'
import { LOGIN_PAGES } from './platform-directory'
import { $workspaces, ownerKey, savePullPlatforms, scopePath } from './workspace-state'

export const platforms: Record<string, string> = Object.fromEntries(LOGIN_PAGES.map(p => [p.id, p.name]))
export type Platform = string
const legacyIds = ['xiaohongshu', 'zhihu', 'weibo']
export const intakeOnly = (site?: string) => Boolean(site && site !== 'xiaohongshu' && site !== 'zhihu')

function useEligibleSites(ctx: PluginContext) {
  const owner = useValue(host.state.requestOwner)
  const state = useValue($workspaces)[ownerKey(owner)]
  const revision = useValue($loginStatusRevision)
  const catalog = state?.catalog
  const scope = state?.selected

  const business = catalog?.businesses.find(
    b =>
      b.id === scope?.business_id &&
      !b.archived &&
      (!catalog.current_business_id || catalog.current_business_id === b.id)
  )

  const manual = (catalog?.accounts.find(a => a.id === business?.account)?.manual_platforms ?? []).filter(
    p => !p.needs_home_confirmation && !weiboOrigin(p) && p.url.startsWith('https://')
  )

  const pages = [...LOGIN_PAGES, ...manual]
  const [data, setData] = useState<{ key: string; ids: string[]; error?: string }>()
  const path = scope && business ? scopePath('/platforms', scope) : ''
  const key = JSON.stringify([ownerKey(owner), path, business?.account, catalog?.run_epoch, manual.map(p => p.id)])
  const [refresh, setRefresh] = useState(0)
  useEffect(() => {
    if (!path) {return}
    let disposed = false

    async function read() {
      try {
        const result = await ctx.rest<PlatformLogins>(path)
        const rows = [...result.platforms, ...(result.manual_platforms ?? [])]

        if (!disposed)
          {setData({
            key,
            ids: rows
              .filter(p => p.state === 'logged_in' && !p.account_mismatch && p.observed_state !== 'verification')
              .map(p => p.id)
          })}
      } catch {
        if (!disposed) {setData({ key, ids: [], error: '登录状态读取失败，请重新展开菜单或到「运营平台」检查。' })}
      }
    }

    void read()

    return () => {
      disposed = true
    }
  }, [ctx, key, path, revision, refresh])
  const ready = data?.key === key
  const ids = path ? (ready ? data.ids : []) : catalog?.businesses.length ? [] : legacyIds

  return {
    loginOwner: business ? { ...owner, account_id: business.account } : undefined,
    pages,
    available: pages.filter(p => ids.includes(p.id)),
    loading: Boolean(path && !ready),
    loginError: ready ? data.error : undefined,
    reload: () => setRefresh(n => n + 1)
  }
}

const legacyKey = 'messages.pullPlatforms'

interface Edit {
  pending?: Platform[]
  error?: string
}

// A save may outlive the page that started it. Serialize only within the owning Profile.
const $edits = map<Record<string, Edit>>({})
const writes = new Map<string, Promise<void>>()

export function usePullPlatforms(ctx: PluginContext) {
  const sites = useEligibleSites(ctx)
  const owner = useValue(host.state.requestOwner)
  const key = ownerKey(owner)
  const saved = useValue($workspaces)[key]?.catalog?.pull_platforms
  const edit = useValue($edits)[key]

  const localDefault =
    (!owner.connectionId || owner.connectionId === 'local') && (!owner.profile || owner.profile === 'default')

  const [legacy, setLegacy] = useState<Platform[]>(() => {
    // The old unscoped preference cannot identify a remote or secondary Profile.
    if (!localDefault) {
      return ['xiaohongshu']
    }

    const value = ctx.storage.get<unknown>(legacyKey, null)

    if (!Array.isArray(value)) {
      return ['xiaohongshu']
    }

    return [...new Set(value.filter((id): id is Platform => legacyIds.includes(id)))]
  })

  const selected = edit?.pending ?? saved ?? legacy

  const toggle = (id: Platform, checked: boolean) => {
    const next = checked ? [...selected, id] : selected.filter(value => value !== id)

    // Older gateways omit the field. A new gateway returns null until the first save.
    if (saved === undefined) {
      if (localDefault) {
        ctx.storage.set(legacyKey, next)
      }

      setLegacy(next)

      return
    }

    $edits.setKey(key, { pending: next })
    const previous = writes.get(key) ?? Promise.resolve()

    const write = previous
      .then(() => savePullPlatforms(ctx, owner, next))
      .then(
        () => finish(),
        () => finish('接收平台保存失败，已恢复上次保存的选择，请重新勾选。')
      )

    function finish(error?: string) {
      if (writes.get(key) !== write) {
        return
      }

      writes.delete(key)
      $edits.setKey(key, error ? { error } : undefined)
    }

    writes.set(key, write)
  }

  const active = selected.filter(id => sites.available.some(p => p.id === id))

  return {
    ...sites,
    selected: active,
    toggle,
    saving: Boolean(edit?.pending),
    error: edit?.error,
    localOnly: saved === undefined
  }
}
