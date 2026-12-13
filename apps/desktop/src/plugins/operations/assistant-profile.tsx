import { Button, type CronBlueprintOwner, Input, type PluginContext, Textarea } from '@hermes/plugin-sdk'
import { useState } from 'react'
import { AssistantAvatar } from './assistant-avatar'
import { PortraitPicker, type PortraitChoice } from './portrait-picker'
import { loadWorkspaces, type WorkspaceBusiness } from './workspace-state'

export interface ProfileProps {
  ctx: PluginContext
  owner: CronBlueprintOwner
  business: WorkspaceBusiness
  epoch: number
}
export function AssistantProfileEditor(props: ProfileProps) {
  const [open, toggle] = useState(false)
  return (
    <details open={open} className="space-y-3 text-sm" onToggle={e => toggle(e.currentTarget.open)}>
      <summary className="cursor-pointer">助手个人资料 · {props.business.assistant?.name || '业务助手'}</summary>
      {open && <ProfileForm {...props} close={() => toggle(false)} />}
    </details>
  )
}

export function ProfileForm({ ctx, owner, business, epoch, close }: { close: () => void } & ProfileProps) {
  const profile = business.assistant
  const [name, setName] = useState(profile?.name || '')
  const [style, setStyle] = useState(profile?.style || '')
  const [choice, pick] = useState<PortraitChoice>({ portrait: profile?.portrait || '', avatar: profile?.avatar || '' })
  const [choosing, setChoosing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [revision] = useState(profile?.revision ?? 0)
  const changed = revision !== (profile?.revision ?? 0)
  const visual = {
    profile: { ...choice, revision, name },
    business: business.id,
    ctx,
    owner,
    preview: choice.image ? 'data:image/webp;base64,' + choice.image : undefined
  }
  const save = async () => {
    if (busy || changed) return
    setBusy(true)
    setError('')
    try {
      await ctx.rest('/assistant/business-profile', {
        method: 'PUT',
        owner,
        body: { business: business.id, epoch, revision, name, style, ...choice }
      })
      await loadWorkspaces(ctx, owner)
      close()
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <fieldset disabled={busy} className="assistant-portrait-pane grid min-w-0 max-w-xl gap-4 text-sm">
      <div className="flex flex-col items-center gap-1">
        <AssistantAvatar {...visual} size={96} kind="profile" />
        <strong className="max-w-full truncate text-base">{name || '业务助手'}</strong>
        <span className="text-muted-foreground">{business.name} · AI 运营助手</span>
        <Button variant="link" aria-expanded={choosing} onClick={() => setChoosing(!choosing)}>
          {choosing ? '收起头像选择' : '更换头像'}
        </Button>
      </div>
      {choosing && (
        <>
          <div className="flex flex-wrap items-center justify-center gap-3 text-xs text-muted-foreground">
            {[20, 28, 36].map(size => (
              <span className="inline-flex items-center gap-1" key={size}>
                <AssistantAvatar {...visual} size={size} />
                {size}px
              </span>
            ))}
          </div>
          <PortraitPicker
            business={business.id}
            ctx={ctx}
            owner={owner}
            epoch={epoch}
            revision={revision}
            choice={choice}
            pick={pick}
          />
        </>
      )}
      <label className="grid gap-1">
        助手称呼
        <Input maxLength={24} value={name} onChange={e => setName(e.target.value)} placeholder="例如 小夏" />
      </label>
      <label className="grid gap-1">
        工作风格
        <Textarea
          rows={2}
          maxLength={200}
          value={style}
          onChange={e => setStyle(e.target.value)}
          placeholder="例如 像和熟客聊天一样自然"
        />
      </label>
      <p className="text-muted-foreground">只影响本业务。新任务参考工作风格，更换头像不会修改历史消息或发布权限。</p>
      {changed && <p role="alert">资料已在其他窗口更新。请先保留需要的修改，取消并重新打开。</p>}
      {error && <p role="alert">{error}</p>}
      <div className="flex gap-2">
        <Button disabled={changed} onClick={() => void save()}>
          {busy ? '正在保存…' : '保存助手资料'}
        </Button>
        <Button variant="ghost" onClick={close}>
          取消
        </Button>
      </div>
    </fieldset>
  )
}
