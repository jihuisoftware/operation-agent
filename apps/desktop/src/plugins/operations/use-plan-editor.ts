import { type CronBlueprintOwner, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import type { BlueprintCatalog, BlueprintPreview } from './blueprint-types'
import { withTopicDefaults } from './business-config'
import { initialPlan } from './plan-config'
import type { Policy } from './types'
import {
  $workspaceDirty,
  $workspaces,
  type OperationScope,
  ownerKey,
  scopeKey,
  updateTopicName
} from './workspace-state'

export function replacesSavedValue(change: BlueprintPreview['changes'][number]): boolean {
  if (['enabled', 'paused'].includes(change.field)) {
    return false
  }

  if (Array.isArray(change.before)) {
    return change.before.some(value => !(change.after as unknown[]).includes(value))
  }

  if (change.before && typeof change.before === 'object') {
    return Object.entries(change.before).some(([key, value]) =>
      replacesSavedValue({ field: key, before: value, after: (change.after as Record<string, unknown>)[key] })
    )
  }

  return Boolean(change.before) && change.before !== change.after
}

function planChanged(draft: Policy, saved: Policy) {
  return JSON.stringify(withTopicDefaults(draft)) !== JSON.stringify(withTopicDefaults(saved))
}

export function usePlanEditor(ctx: PluginContext, owner: CronBlueprintOwner, editorScope?: OperationScope) {
  const [catalog, setCatalog] = useState<BlueprintCatalog | null>(null)
  const [policy, setPolicy] = useState<Policy | null>(null)
  const [preview, setPreview] = useState<BlueprintPreview | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [confirm, setConfirm] = useState(false)
  const retry = useRef<{ signature: string; id: string } | null>(null)
  const inFlight = useRef(false)
  const canSaveSettings = Boolean(catalog && policy && (catalog.version === 0 || planChanged(policy, catalog.policy)))

  const scope = useRef(editorScope ?? $workspaces.get()[ownerKey(owner)]?.selected).current
  const key = scope && scopeKey(owner, scope)
  const live = useRef(true)
  const edits = useRef({ plan: false, review: false })

  const markDirty = (part: 'plan' | 'review', dirty: boolean) => {
    edits.current[part] = dirty

    if (key && live.current) {
      const dirty = edits.current.plan || edits.current.review
      $workspaceDirty.set({ ...$workspaceDirty.get(), [ownerKey(owner)]: dirty ? key : undefined })
    }
  }

  // This flag fences writes from a disposed owner, independently of the workspace atom.
  // eslint-disable-next-line no-restricted-syntax
  useEffect(() => {
    live.current = true

    return () => {
      live.current = false

      if (key && $workspaceDirty.get()[ownerKey(owner)] === key) {
        $workspaceDirty.set({ ...$workspaceDirty.get(), [ownerKey(owner)]: undefined })
      }
    }
  }, [key, owner])
  const loadedVersion = useRef<number | null>(null)
  const [serverRevision, setServerRevision] = useState(0)
  useEffect(() => {
    const refresh = (event: Event) => {
      if ((event as CustomEvent).detail !== ownerKey(owner)) {return}
      setServerRevision(v => v + 1)
    }

    window.addEventListener('operations-settings-updated', refresh)

    return () => window.removeEventListener('operations-settings-updated', refresh)
  }, [owner])
  // Keep the last accepted server revision while local edits prevent a catalog refresh.
  // eslint-disable-next-line no-restricted-syntax
  useEffect(() => {
    let disposed = false
    void ctx
      .rest<BlueprintCatalog>('/blueprints')
      .then(value => {
        if (!disposed) {
          if (edits.current.plan || edits.current.review) {
            if (value.version !== loadedVersion.current) {setNotice('服务器设置已更新，请保留本地草稿并核对版本后保存')}

            return
          }

          loadedVersion.current = value.version
          setCatalog(value)
          setPolicy(initialPlan(value))
        }
      })
      .catch(reason => {
        if (!disposed) {
          setError(String(reason))
        }
      })

    return () => {
      disposed = true
    }
  }, [serverRevision, ctx])
  useEffect(() => {
    if (!policy || !catalog) {
      return
    }

    let disposed = false

    const timer = setTimeout(
      () =>
        void ctx
          .rest<BlueprintPreview>('/blueprints/preview', {
            method: 'POST',
            body: { version: catalog.version, policy: withTopicDefaults(policy) }
          })
          .then(value => {
            if (!disposed) {
              setPreview(value)
              setError('')
            }
          })
          .catch(reason => {
            if (!disposed) {
              setPreview(null)
              setError(String(reason))
            }
          }),
      250
    )

    return () => {
      disposed = true
      clearTimeout(timer)
    }
  }, [ctx, policy, catalog])

  const change = (next: Policy) => {
    if (!catalog || inFlight.current) {return}
    markDirty('plan', planChanged(next, catalog.policy))
    setPolicy(next)
    setNotice('')
    setPreview(null)
    setConfirm(false)
  }

  const save = async (start: boolean) => {
    if (!policy || !catalog || !preview || inFlight.current || (!start && !canSaveSettings)) {
      return
    }

    const expanded =
      preview.changes.some(c => ['manual_confirmation', 'modules', 'allowed', 'receive', 'scheduled_inboxes', 'inbox_drafts'].includes(c.field)) &&
      ['publish', 'comments', 'dm', 'follow'].some(key => policy.modules[key])

    if (!confirm && (expanded || preview.changes.some(c => c.field === 'web_distribution') || (catalog.version > 0 && preview.changes.some(replacesSavedValue)))) {
      setConfirm(true)

      return
    }

    const payload = { version: catalog.version, policy: withTopicDefaults(policy), start, start_mode: 'daily' }
    const signature = JSON.stringify(payload)

    if (retry.current?.signature !== signature) {
      retry.current = { signature, id: crypto.randomUUID() }
    }

    inFlight.current = true
    setBusy(true)
    setError('')

    try {
      await ctx.rest('/quick-start', {
        method: 'POST',
        body: { ...payload, request_id: retry.current.id }
      })
      const current = await ctx.rest<BlueprintCatalog>('/blueprints')
      retry.current = null
      setPreview(null)
      loadedVersion.current = current.version
      setCatalog(current)
      setPolicy(current.policy)
      markDirty('plan', false)

      if (scope) {updateTopicName(owner, scope, current.policy.topic)}
      setConfirm(false)
      setNotice(start ? '每日运营已启用，可在「工作计划 → 今日日程」查看进度。' : '已保存，可继续补充详细设置。')
    } catch (reason) {
      setError(String(reason))
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }

  const reviewChanged = (dirty: boolean) => markDirty('review', dirty)

  return { canSaveSettings, reviewChanged, catalog, policy, preview, busy, error, notice, confirm, change, save }
}
