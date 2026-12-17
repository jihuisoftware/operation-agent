import { host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { map } from 'nanostores'
import { useState } from 'react'

import { $workspaces, ownerKey, savePullPlatforms } from './workspace-state'

export const platforms = { xiaohongshu: '小红书', zhihu: '知乎', weibo: '微博' } as const
export type Platform = keyof typeof platforms
export const platformIds = Object.keys(platforms) as Platform[]
const legacyKey = 'messages.pullPlatforms'

interface Edit {
  pending?: Platform[]
  error?: string
}

// A save may outlive the page that started it. Serialize only within the owning Profile.
const $edits = map<Record<string, Edit>>({})
const writes = new Map<string, Promise<void>>()

export function usePullPlatforms(ctx: PluginContext) {
  const owner = useValue(host.state.requestOwner)
  const key = ownerKey(owner)
  const saved = useValue($workspaces)[key]?.catalog?.pull_platforms
  const edit = useValue($edits)[key]

  const localDefault = (!owner.connectionId || owner.connectionId === 'local') && (!owner.profile || owner.profile === 'default')

  const [legacy, setLegacy] = useState<Platform[]>(() => {
    // The old unscoped preference cannot identify a remote or secondary Profile.
    if (!localDefault) {
      return ['xiaohongshu']
    }

    const value = ctx.storage.get<unknown>(legacyKey, null)

    if (!Array.isArray(value)) { return ['xiaohongshu'] }

    return [...new Set(value.filter((id): id is Platform => platformIds.includes(id)))]
  })

  const selected = edit?.pending ?? saved ?? legacy

  const toggle = (id: Platform, checked: boolean) => {
    const next = checked ? [...selected, id] : selected.filter(value => value !== id)

    // Older gateways omit the field. A new gateway returns null until the first save.
    if (saved === undefined) {
      if (localDefault) { ctx.storage.set(legacyKey, next) }
      setLegacy(next)

      return
    }

    $edits.setKey(key, { pending: next })
    const previous = writes.get(key) ?? Promise.resolve()

    const write = previous.then(() => savePullPlatforms(ctx, owner, next)).then(
      () => finish(),
      () => finish('接收平台保存失败，已恢复上次保存的选择，请重新勾选。')
    )

    function finish(error?: string) {
      if (writes.get(key) !== write) { return }
      writes.delete(key)
      $edits.setKey(key, error ? { error } : undefined)
    }

    writes.set(key, write)
  }

  return { selected, toggle, saving: Boolean(edit?.pending), error: edit?.error, localOnly: saved === undefined }
}
