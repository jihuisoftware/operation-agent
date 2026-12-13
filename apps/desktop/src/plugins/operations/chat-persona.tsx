import {
  Button,host,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  type PluginContext,
  type CronBlueprintOwner,
  useChatIdentity,
  useValue
} from '@hermes/plugin-sdk'
import { useMemo, useState } from 'react'
import { AssistantAvatar } from './assistant-avatar'
import { ProfileForm } from './assistant-profile'
import type { AssistantProfile } from './business-chat'
import { guardWorkspaceChange, workspaceLink } from './workspace-navigation'
import { $workspaces, ownerKey, scopePath,type WorkspaceBusiness } from './workspace-state'

export interface BusinessIdentity {
  business: string
  name: string
  epoch: number
  read_only: boolean
  assistant: AssistantProfile
}
interface Props {
  ctx: PluginContext
  owner: CronBlueprintOwner
  business: WorkspaceBusiness
  epoch: number
  readOnly: boolean
}

function Nameplate({ welcome = false, ...props }: Props & { welcome?: boolean }) {
  const { ctx, owner, business, readOnly } = props
  const [open, setOpen] = useState(false)
  const assistant = business.assistant
  const state=useValue($workspaces)[ownerKey(owner)]
  const topics=state?.catalog?.topics.filter(t=>t.business_id===business.id&&!t.archived)??[]
  const topic=topics.find(t=>t.id===state?.selected?.topic_id)??topics[0]
  const scope=topic && {business_id:business.id,topic_id:topic.id}
  const go=(path:string)=>guardWorkspaceChange(owner,()=>{setOpen(false);host.navigate(path)})
  const name = assistant?.name || '业务助手'
  return (
    <div
      className={
        welcome
          ? 'assistant-portrait-pane w-full text-center'
          : 'assistant-portrait-pane shrink-0 border-b border-(--ui-stroke-tertiary)'
      }
    >
      <div
        className={
          welcome ? 'flex flex-col items-center gap-3 p-4' : 'flex min-h-14 min-w-0 items-center gap-2 px-4 py-1.5'
        }
      >
        <button
          type="button"
          className={
            'inline-flex min-h-10 min-w-0 max-w-full cursor-pointer items-center gap-2 rounded-md focus-visible:ring-2 focus-visible:ring-ring ' +
            (welcome ? 'flex-col text-center' : 'text-left')
          }
          aria-label={'查看' + name + '的个人资料'}
          onClick={() => setOpen(true)}
        >
          <AssistantAvatar
            ctx={ctx}
            owner={owner}
            business={business.id}
            profile={assistant}
            size={welcome ? 64 : 36}
            kind={welcome ? 'welcome' : 'heading'}
          />
          <span className="min-w-0 max-w-full">
            <span className="flex min-w-0 items-center gap-2">
              <strong className="truncate">{name}</strong>
              <span className="shrink-0 text-xs text-muted-foreground">AI 运营助手</span>
            </span>
            <span className="block truncate text-xs text-muted-foreground">{business.name}</span>
          </span>
        </button>
        {readOnly ? (
          <span className="ml-auto shrink-0 text-xs text-muted-foreground">已停止</span>
        ) : (
          welcome && <p className="text-sm text-muted-foreground">今天想先聊聊选题，还是安排一下运营计划？</p>
        )}
        {welcome && scope && !readOnly && <div className="flex flex-wrap justify-center gap-2">
         <Button variant="outline" onClick={()=>go(workspaceLink('plan',scope))}>先试写一篇</Button>
         <Button variant="ghost" onClick={()=>go(scopePath('/operator',scope))}>查看工作计划</Button>
        </div>}
      </div>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>助手个人资料</DialogTitle>
            <DialogDescription>
              {business.name} · {readOnly ? '历史业务，只读' : '保存后应用到该业务'}
            </DialogDescription>
          </DialogHeader>
          {!readOnly && scope && <div className="flex flex-wrap gap-2">
           <Button variant="outline" onClick={()=>go(scopePath('/operator?view=experience',scope))}>偏好与经验</Button>
           <Button variant="outline" onClick={()=>go(workspaceLink('plan',scope))}>工作权限</Button>
           <Button variant="outline" onClick={()=>go('/token-usage')}>用量与费用</Button>
          </div>}
          {readOnly ? (
            <div className="grid justify-items-center gap-2">
              <AssistantAvatar
                ctx={ctx}
                owner={owner}
                business={business.id}
                profile={assistant}
                size={96}
                kind="profile"
              />
              <strong>{name}</strong>
              <p>{assistant?.style}</p>
            </div>
          ) : (
            <ProfileForm {...props} close={() => setOpen(false)} />
          )}
        </DialogContent>
      </Dialog>
    </div>
  )
}

interface Source {
  profile: string | null
  connectionId: string | null
  origin?: { pluginId: string; preparePath: string }
}
export function useBusinessIdentity(ctx: PluginContext, surface: Source, info?: BusinessIdentity | null) {
  const { connectionId, profile, origin } = surface
  const owner = useMemo(() => ({ connectionId, profile }), [connectionId, profile])
  const catalog = useValue($workspaces)[ownerKey(owner)]?.catalog
  const params =
    origin?.pluginId === 'operations' && origin.preparePath.startsWith('/assistant/prepare?')
      ? new URLSearchParams(origin.preparePath.split('?')[1])
      : null
  const id = info?.business || (params?.get('kind') === 'business' ? params.get('business') : null)
  const entry = catalog?.businesses.find(b => b.id === id)
  const active =
    entry?.assistant && entry.assistant.revision >= (info?.assistant?.revision ?? 0) ? entry.assistant : info?.assistant
  const fresh = useMemo(
    () =>
      active
        ? {
            name: active.name,
            style: active.style,
            avatar: active.avatar,
            portrait: active.portrait,
            revision: active.revision
          }
        : undefined,
    [active?.name, active?.style, active?.avatar, active?.portrait, active?.revision]
  )
  const readOnly = !!(info?.read_only || entry?.paused || entry?.archived)
  const epoch = info?.epoch ?? catalog?.run_epoch ?? 0
  const name = entry?.name || info?.name
  const presentation = useMemo(() => {
    if (!id || !name) return null
    const business = { id, name, assistant: fresh, category: '', account: '', archived: 0, paused: Number(readOnly) }
    const props = { business, ctx, owner, epoch, readOnly }
    return {
      name: fresh?.name || '业务助手',
      header: <Nameplate key={id} {...props} />,
      welcome: <Nameplate key={id} {...props} welcome />,
      avatar: <AssistantAvatar business={id} ctx={ctx} owner={owner} profile={fresh} kind="reply" size={28} />
    }
  }, [ctx, id, name, fresh, readOnly, epoch, owner])
  useChatIdentity(presentation)
}
