import {
  Button,
  type CronBlueprintOwner,
  host,
  type PluginContext,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger
} from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { BlueprintCatalog } from './blueprint-types'
import { BudgetFields, ScheduleFields } from './blueprint-fields'
import { timezoneChoices } from './configuration-presets'
import { OperationFields, PlanForm } from './plan-form'
import { Problem } from './simple-problem'
import { SimplePlan } from './simple-plan'
import { PlanReadiness } from './plan-readiness'
import { PlanSave } from './plan-save'
import { ReviewPolicySettings } from './review-policy'
import type { Policy } from './types'
import { useOwnerContext } from './use-owner-context'
import { Experience } from './web-automation/report'
import { WritingTrial } from './writing-trial'
import { usePlanEditor } from './use-plan-editor'
import { currentWorkspaceLink, guardWorkspaceChange, workspaceLink } from './workspace-navigation'
import { chooseScope, type OperationScope,scopePath } from './workspace-state'

interface Props {
  ctx: PluginContext
  owner: CronBlueprintOwner
  initialTab?: 'content' | 'operations'
  scope?: OperationScope
}

export function PlanEditor({ ctx, initialTab, owner, scope }: Props) {
  const bound = useOwnerContext(ctx, owner)

  return (
    <OwnedEditor
      ctx={bound}
      initialTab={initialTab}
      key={JSON.stringify([owner, scope?.business_id, scope?.topic_id])}
      owner={owner}
      scope={scope}
    />
  )
}

function ScheduleSummary({ policy, label }: { policy: Policy; label: string }) {
  const { work_start, work_end, timezone, draft_goal, inbox_interval } = policy
  const parts: string[] = []

  if (work_start && work_end) {
    const zone = timezoneChoices.find(choice => choice.value === timezone)?.label || timezone
    parts.push(`运营时段 ${work_start}–${work_end}（${zone}）`)
  }

  if (draft_goal != null && draft_goal > 0) {
    parts.push(`每日新稿目标 ${draft_goal} 篇`)
  }

  if (inbox_interval != null && inbox_interval > 0) {
    const interval = inbox_interval % 60 === 0 ? `${inbox_interval / 60} 小时` : `${inbox_interval} 分钟`
    parts.push(`收件间隔 ${interval}`)
  }

  return parts.length ? (
    <p className="text-muted-foreground">
      {label} · {parts.join('，')}
    </p>
  ) : null
}

function OwnedEditor({ ctx, initialTab, owner, scope }: Props) {
  const editor = usePlanEditor(ctx, owner, scope)
  const [mode, setMode] = useState<'initial' | 'simple' | 'expert'>(initialTab === 'operations' ? 'expert' : 'initial')
  const [pending, setPending] = useState(false)
  const simple = mode !== 'expert'
  const [tab, setTab] = useState<string>(initialTab ?? 'content')
  const { catalog, policy, preview, error, notice, change } = editor

  const navigate = (path: string) =>
    guardWorkspaceChange(owner, () => {
      if (scope) {
        chooseScope(owner, scope, false)
      }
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
        <PlanMode
          onPending={setPending}
          simple={simple}
          policy={policy}
          change={change}
          busy={editor.busy}
          toggle={() => {
            setPending(false)
            setMode(simple ? 'expert' : 'simple')
            setTab('content')
          }}
        />
        {mode !== 'initial' && (
          <div hidden={simple}>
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
                  <Experience api={(path,body)=>ctx.rest(scope?scopePath(path,scope):path,{owner,method:body?'POST':'GET',body})}/>
                </fieldset>
                <fieldset className="min-w-0 space-y-4" disabled={editor.busy}>
                  <legend className="font-medium">时间与数量</legend>
                  <ScheduleSummary
                    label={first ? '新计划预览' : editor.canSaveSettings ? '修改预览' : '已保存设置'}
                    policy={policy}
                  />
                  <ScheduleFields onChange={change} policy={policy} />
                </fieldset>
                <fieldset className="min-w-0 space-y-4" disabled={editor.busy}>
                  <legend className="font-medium">每日额度</legend>
                  <BudgetFields onChange={change} policy={policy} />
                </fieldset>
                {policy.manual_confirmation && (
                  <p>半自动运营期间，稿件和评论需要人工确认。下面的审核策略仅在取消此限制后生效。</p>
                )}
                <ReviewPolicySettings ctx={ctx} onDirty={editor.reviewChanged} />
              </TabsContent>
            </Tabs>
          </div>
        )}
        <SetupHints simple={simple} policy={policy} change={change} catalog={catalog} navigate={navigate} />
        <WritingTrial
          ctx={ctx}
          navigate={navigate}
          scope={scope}
          version={catalog.version}
          policy={policy}
          ready={catalog.model_ready}
        />
        {catalog.draft?.version === catalog.version && (
          <Button onClick={() => change(catalog.draft!.policy)} variant="outline">
            恢复之前保存的配置草稿
          </Button>
        )}
        {preview?.readiness && (
          <details open={!simple}>
            <summary className="cursor-pointer text-muted-foreground">查看运行条件</summary>
            <PlanReadiness navigate={navigate} rows={preview.readiness} />
          </details>
        )}
        {preview?.blocking?.length ? <p role="alert">{preview.blocking.join('；')}</p> : null}
        <section className="space-y-2 border-t pt-4">
          <DailySummary policy={policy} />
          <PlanSave {...editor} pending={pending} first={first} />
        </section>
      </div>
      {error && <Problem error={error} navigate={navigate} />}
      {notice && <p role="status">{notice}</p>}
      <Button
        hidden={simple}
        onClick={() => navigate(scope ? workspaceLink('history', scope) : currentWorkspaceLink('history', owner))}
        variant="link"
      >
        查看运营台账与临时任务
      </Button>
    </section>
  )
}

function DailySummary({ policy }: { policy: Policy }) {
  return (
    <>
      <h3 className="font-medium">每日运营</h3>
      <p className="text-muted-foreground">
        每日目标 {policy.draft_goal ?? 1} 篇 ·{' '}
        {policy.work_start && policy.work_end && `${policy.work_start}–${policy.work_end} · `}{' '}
        {policy.model_tokens == null ? '未单独限制 AI 用量' : '每日最多 ' + policy.model_tokens + ' Token'}
      </p>
    </>
  )
}

interface PlanModeProps {
  simple: boolean
  policy: Policy
  change: (value: Policy) => void
  busy: boolean
  onPending: (pending: boolean) => void
  toggle: () => void
}
function PlanMode({ simple, policy, change, busy, toggle, onPending }: PlanModeProps) {
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-lg font-semibold">运营计划</h2>
        <Button variant="ghost" onClick={toggle}>
          {simple ? '切换到专业模式' : '切换到简易模式'}
        </Button>
      </div>
      {simple && <SimplePlan onPending={onPending} busy={busy} change={change} policy={policy} />}
    </>
  )
}

interface SummaryProps {
  catalog: BlueprintCatalog
  policy: Policy
  navigate: (path: string) => void
}
function ModelSummary({ catalog, policy, navigate }: SummaryProps) {
  if (!catalog.model_hints) return null
  return (
    <details className="space-y-2">
      <summary>启动条件与费用</summary>
      <p>
        文字模型 ·{' '}
        {catalog.model_ready === false ? '请先配置' : catalog.model_ready ? '已配置，尚未试连' : '请确认所选服务可用'}
      </p>
      {policy.modules.content && (
        <p>
          封面评审 · {catalog.model_hints.vision ? '已指定视觉模型' : '请确认模型具备看图能力，无法评审时请人工核对'}
        </p>
      )}
      {policy.modules.content && policy.image_mode !== 'basic' && (
        <p>图片生成 · {catalog.model_hints.image ? '已指定生图模型' : '未指定独立生图模型，可以选用本地模板'}</p>
      )}
      <p>
        授权素材 {catalog.assets.filter(a => a && !a.revoked).length} 项。配置检查不会调用模型。手动测试连接时可能计费。
      </p>
      <Button variant="link" onClick={() => navigate('/settings?tab=providers')}>
        查看模型连接
      </Button>
    </details>
  )
}

function SetupHints({
  simple,
  policy,
  change,
  catalog,
  navigate
}: SummaryProps & { simple: boolean; change: (value: Policy) => void }) {
  if (simple)
    return catalog.model_ready === false ? (
      <Button variant="link" onClick={() => navigate('/settings?tab=providers')}>
        连接文字模型
      </Button>
    ) : null
  return (
    <>
      {policy.modules.content && (
        <p className="text-muted-foreground">
          文字试写只用文字模型。封面检查需要视觉模型。
          {policy.image_mode === 'basic' ? '当前使用本地模板，不请求新底图。' : '杂志组图需要生图服务。'}
          <Button variant="link" onClick={() => change({ ...policy, image_mode: 'basic' })}>
            选用本地模板
          </Button>
        </p>
      )}
      <ModelSummary catalog={catalog} policy={policy} navigate={navigate} />
    </>
  )
}
