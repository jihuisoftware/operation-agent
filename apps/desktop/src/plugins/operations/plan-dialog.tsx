import {
  Button, type CronBlueprintOwner, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
  DialogTrigger, type PluginContext
} from '@hermes/plugin-sdk'
import { useMemo, useState } from 'react'

import { ArchivedPlan } from './archived-plan'
import { PlanEditor } from './plan-editor'
import { guardWorkspaceChange } from './workspace-navigation'
import { scopedContext } from './workspace-state'

interface Props {
  ctx: PluginContext
  owner: CronBlueprintOwner
  businessId: string
  topicId: string
  children: string
  name: string
  archived?: boolean
  variant?: 'ghost'
}

export function PlanDialogButton({ ctx, owner, businessId, topicId, name, children, archived, variant }: Props) {
  const [open, setOpen] = useState(false)
  const scope = useMemo(() => ({ business_id: businessId, topic_id: topicId }), [businessId, topicId])
  const scoped = useMemo(() => scopedContext(ctx, owner, scope), [ctx, owner, scope])

  return <Dialog onOpenChange={next => guardWorkspaceChange(owner, () => setOpen(next), next ? undefined : '放弃修改并关闭')} open={open}>
    <DialogTrigger asChild><Button size="sm" variant={variant}>{children}</Button></DialogTrigger>
    <DialogContent bodyClassName="flex max-h-[85vh] flex-col gap-0 overflow-hidden p-0" className="w-[94vw] max-w-4xl">
      <DialogHeader className="shrink-0 border-b px-6 py-4">
        <DialogTitle>运营计划</DialogTitle>
        <DialogDescription>{name}</DialogDescription>
      </DialogHeader>
      <div className="min-h-0 overflow-y-auto">
        {archived ? <ArchivedPlan ctx={scoped} scope={scope} /> : <PlanEditor ctx={scoped} owner={owner} scope={scope} />}
      </div>
    </DialogContent>
  </Dialog>
}
