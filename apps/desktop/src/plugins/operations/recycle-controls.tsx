import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  host,
  type PluginContext,
  useValue
} from '@hermes/plugin-sdk'
import { useRef, useState } from 'react'

import { DeleteIcon } from './delete-icon'
import { guardWorkspaceChange } from './workspace-navigation'
import { $workspaces, loadWorkspaces, type OperationScope, ownerKey, scopeKey } from './workspace-state'
import { localBin } from './writing/journal'
import { draftListRevision, lastEditor, retireOffline } from './writing/workspace'

export const recyclePath = '/operations/preferences?view=trash'
export const endpoint = '/workspaces/trash'
export interface WorkTarget {
  kind: 'content' | 'draft'
  id: string
  revision?: number
}
interface Target {
  kind: 'business' | 'topic' | 'works'
  business_id: string
  topic_id?: string
  items?: WorkTarget[]
}
interface Preview {
  ticket: string
  counts: Record<string, number>
  name: string
}
interface Props {
  ctx: PluginContext
  target: Target
  label: string
  after: (id: string) => void
  disabled?: boolean
  overlay?: boolean
}

const labels: Record<string, string> = {
  topics: '个主题',
  works: '件作品',
  drafts: '篇写作草稿',
  tasks: '个待处理任务',
  experience: '条运营经验',
  web_lessons: '条网页教学记录',
  phone_lessons: '条手机教学记录',
  phone_shares: '条手机分享记录',
  pending_phone: '项手机试跑或存卡待核对',
  scheduled: '项排期或待发布任务',
  published: '条已发布记录将保留'
}

export function RecycleButton({ ctx, target, label, after, disabled, overlay }: Props) {
  const owner = useValue(host.state.requestOwner)
  const [preview, setPreview] = useState<Preview>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const lock = useRef(false)
  const workspace = target.kind !== 'works'
  const singleDraft = target.items?.length === 1 && target.items[0].kind === 'draft'
  const current = () => ownerKey(owner) === ownerKey(host.state.requestOwner.get())

  async function perform() {
    if (lock.current || !current()) {return}
    lock.current = true
    setBusy(true)
    setError('')

    try {
      const value =
        preview ??
        (await ctx.rest<Preview>(endpoint, { method: 'POST', owner, body: { ...target, action: 'preview' } }))

      if (!current()) {return}

      if (!preview && !singleDraft) {
        setPreview(value)

        return
      }

      const result = await ctx.rest<{ id: string }>(endpoint, {
        method: 'POST',
        owner,
        body: { ...target, action: 'delete', ticket: value.ticket }
      })

      if (current()) {
        setPreview(undefined)
        after(result.id)
      }
    } catch (reason) {
      setPreview(undefined)
      setError(String(reason).replace(/^Error:\s*/, ''))
    } finally {
      lock.current = false
      setBusy(false)
    }
  }

  return (
    <>
      <DeleteIcon
        busy={busy}
        disabled={disabled}
        label={label}
        onClick={() => guardWorkspaceChange(owner, () => void perform())}
        overlay={overlay}
      />
      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}
      {preview && (
        <Dialog
          onOpenChange={value => {
            if (!value && !busy) {setPreview(undefined)}
          }}
          open
        >
          <DialogContent>
            <DialogHeader>
              <DialogTitle>确认删除「{preview.name}」？</DialogTitle>
              <DialogDescription>移入回收站后保留 30 天。恢复后需要重新确认排期。</DialogDescription>
            </DialogHeader>
            <ul className="space-y-1 text-sm">
              {Object.entries(labels).map(([key, unit]) =>
                preview.counts[key] > 0 ? (
                  <li key={key}>
                    {preview.counts[key]} {unit}
                  </li>
                ) : null
              )}
            </ul>
            {workspace && preview.counts.pending_phone > 0 && (
              <p className="text-sm text-destructive" role="alert">
                建议先用原手机核对教学进度。彻底删除后将无法继续核对，已领取的练习卡也不会因此开放重存。
              </p>
            )}
            <p className="text-sm">
              {workspace
                ? '将停止相关任务并取消排期。平台账号、已发布原文和工作文件夹保持不变。'
                : '删除作品会取消其审核和排期，保留其他草稿、平台原文和发布回执。'}
            </p>
            <div className="flex justify-end gap-2">
              <Button disabled={busy} onClick={() => setPreview(undefined)} variant="outline">
                取消
              </Button>
              <Button disabled={busy} onClick={() => void perform()} variant="destructive">
                确认删除
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </>
  )
}

export function RemoveScope({ ctx, business, topic }: { ctx: PluginContext; business: string; topic?: string }) {
  const owner = useValue(host.state.requestOwner)
  const catalog = useValue($workspaces)[ownerKey(owner)]?.catalog

  const after = async () => {
    await loadWorkspaces(ctx, owner)

    if (ownerKey(owner) !== ownerKey(host.state.requestOwner.get())) {return}

    if (!topic && catalog?.current_business_id === business) {host.navigate('/assistant-home')}
  }

  return (
    <RecycleButton
      after={after}
      ctx={ctx}
      label={
        topic
          ? '删除主题：' + (catalog?.topics.find(t => t.id === topic)?.name || '当前主题')
          : '删除业务：' + (catalog?.businesses.find(b => b.id === business)?.name || '当前业务')
      }
      target={{ business_id: business, topic_id: topic, kind: topic ? 'topic' : 'business' }}
    />
  )
}

export function useWorkRemoval(ctx: PluginContext, scope: OperationScope | undefined, refresh: () => void) {
  const owner = useValue(host.state.requestOwner)
  const [id, setId] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const changed = (key: string) => {
    setId(key)
    setError('')
    draftListRevision.set(draftListRevision.get() + 1)
    refresh()
  }

  async function removeLocal(draft: string) {
    if (!scope || busy) {return}
    const session = scopeKey(owner, scope)
    const key = JSON.stringify([session, draft])
    setBusy(true)
    setError('')

    try {
      await retireOffline(key)
      await localBin(ownerKey(owner), 'delete', key)
      lastEditor.delete(session)
      changed('local:' + key)
    } catch (reason) {
      setError(String(reason))
    } finally {
      setBusy(false)
    }
  }

  const localButton = (draft: string, name: string, overlay = false) => (
    <DeleteIcon
      disabled={busy}
      label={'删除本机草稿：' + (name || '未命名草稿')}
      onClick={() => void removeLocal(draft)}
      overlay={overlay}
    />
  )

  async function undo() {
    if (!scope || busy) {return}
    setBusy(true)

    try {
      if (id.startsWith('local:')) {await localBin(ownerKey(owner), 'restore', id.slice(6))}
      else {await ctx.rest(endpoint, { method: 'POST', owner, body: { action: 'restore', id, ...scope } })}

      changed('')
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }

  const button = (items: WorkTarget[], label: string, disabled = false, overlay = false) =>
    scope &&
    items.length > 0 && (
      <RecycleButton
        after={changed}
        ctx={ctx}
        disabled={disabled}
        key={JSON.stringify(items)}
        label={label}
        overlay={overlay}
        target={{ ...scope, kind: 'works', items }}
      />
    )

  const notice = id && (
    <div className="flex flex-wrap items-center gap-2 text-sm" role="status">
      已移入回收站{' '}
      <Button disabled={busy} onClick={() => void undo()} size="sm" variant="link">
        撤销删除
      </Button>
      <Button onClick={() => host.navigate(recyclePath)} size="sm" variant="link">
        查看回收站
      </Button>
      {error && <span role="alert">{error}</span>}
    </div>
  )

  return { button, localButton, notice: notice || (error && <p role="alert">{error}</p>) }
}
