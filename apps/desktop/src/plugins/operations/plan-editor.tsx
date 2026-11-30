import { Button, type CronBlueprintOwner, host, type PluginContext, Tabs, TabsContent, TabsList, TabsTrigger } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { BudgetFields, ScheduleFields } from './blueprint-fields'
import { timezoneChoices } from './configuration-presets'
import { OperationFields, PlanForm } from './plan-form'
import { PlanReadiness } from './plan-readiness'
import { PlanSave } from './plan-save'
import { ReviewPolicySettings } from './review-policy'
import type { Policy } from './types'
import { useOwnerContext } from './use-owner-context'
import { usePlanEditor } from './use-plan-editor'
import { currentWorkspaceLink, guardWorkspaceChange, workspaceLink } from './workspace-navigation'
import { chooseScope, type OperationScope } from './workspace-state'

interface Props {
  ctx: PluginContext
  owner: CronBlueprintOwner
  initialTab?: 'content' | 'operations'
  scope?: OperationScope
}

export function PlanEditor({ ctx, initialTab, owner, scope }: Props) {
  const bound = useOwnerContext(ctx, owner)

  return <OwnedEditor ctx={bound} initialTab={initialTab} key={JSON.stringify(owner)} owner={owner} scope={scope} />
}

function ScheduleSummary({ policy, label }: { policy: Policy; label: string }) {
  const { work_start, work_end, timezone, draft_goal, inbox_interval } = policy
  const parts: string[] = []

  if (work_start && work_end) {
    const zone = timezoneChoices.find(choice => choice.value === timezone)?.label || timezone
    parts.push(`运营时段 ${work_start}–${work_end}（${zone}）`)
  }

  if (draft_goal != null && draft_goal > 0) {parts.push(`每日新稿目标 ${draft_goal} 篇`)}

  if (inbox_interval != null && inbox_interval > 0) {
    const interval = inbox_interval % 60 === 0 ? `${inbox_interval / 60} 小时` : `${inbox_interval} 分钟`
    parts.push(`收件间隔 ${interval}`)
  }

  return parts.length ? <p className="text-muted-foreground">{label} · {parts.join('，')}</p> : null
}

function OwnedEditor({ ctx, initialTab, owner, scope }: Props) {
  const editor = usePlanEditor(ctx, owner, scope)
  const [tab, setTab] = useState<string>(initialTab ?? 'content')
  const { catalog, policy, preview, error, notice, change } = editor

  const navigate = (path: string) => guardWorkspaceChange(owner, () => {
    if (scope) {chooseScope(owner, scope, false)}
    host.navigate(path)
  })

  if (!catalog || !policy) {
    return (
      <div className="p-4" role="status">
        {error || '正在读取运营计划…'}
        {error && (
          <Button onClick={() => navigate('/settings?tab=plugins')} variant="link">
            管理插件
          </Button>
        )}
      </div>
    )
  }

  const first = catalog.version === 0

  return (
    <section
      aria-label={first ? '快速开始' : '运营计划设置'}
      className="@container mx-auto max-w-4xl space-y-5 p-4 text-sm"
    >
      <div className="space-y-5">
        <Tabs onValueChange={setTab} value={tab}>
          <TabsList aria-label="运营计划设置页签" className="grid w-full grid-cols-2">
            <TabsTrigger value="content">运营内容</TabsTrigger>
            <TabsTrigger value="operations">日常操作</TabsTrigger>
          </TabsList>
          <TabsContent forceMount hidden={tab !== 'content'} value="content">
            <fieldset className="min-w-0 space-y-5" disabled={editor.busy}>
              <PlanForm catalog={catalog} change={change} navigate={navigate} policy={policy} />
            </fieldset>
          </TabsContent>
          <TabsContent className="space-y-5" forceMount hidden={tab !== 'operations'} value="operations">
            <fieldset className="min-w-0 space-y-4" disabled={editor.busy}>
              <legend className="font-medium">工作方式与权限</legend>
              <OperationFields change={change} policy={policy} />
            </fieldset>
            <fieldset className="min-w-0 space-y-4" disabled={editor.busy}>
              <legend className="font-medium">时间与数量</legend>
              <ScheduleSummary label={first ? '新计划预览' : editor.canSaveSettings ? '修改预览' : '已保存设置'} policy={policy} />
              <ScheduleFields onChange={change} policy={policy} />
            </fieldset>
            <fieldset className="min-w-0 space-y-4" disabled={editor.busy}>
              <legend className="font-medium">每日额度</legend>
              <BudgetFields onChange={change} policy={policy} />
            </fieldset>
            <ReviewPolicySettings ctx={ctx} onDirty={editor.reviewChanged} />
          </TabsContent>
        </Tabs>
        {catalog.draft?.version === catalog.version && (
          <Button onClick={() => change(catalog.draft!.policy)} variant="outline">
            恢复之前保存的配置草稿
          </Button>
        )}
        {preview?.readiness && <PlanReadiness navigate={navigate} rows={preview.readiness} />}
        {preview?.blocking?.length ? <p role="alert">{preview.blocking.join('；')}</p> : null}
        <PlanSave {...editor} first={first} />
      </div>
      {error && (
        <p className="text-destructive" role="alert">
          {error}
        </p>
      )}
      {notice && <p role="status">{notice}</p>}
      <Button onClick={() => navigate(scope ? workspaceLink('history', scope) : currentWorkspaceLink('history', owner))} variant="link">查看运营台账与临时任务</Button>
    </section>
  )
}
