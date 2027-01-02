import {
  Badge,
  Button,
  Codicon,
  type CronBlueprintOwner,
  host,
  type PluginContext,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger
} from '@hermes/plugin-sdk'
import { useState } from 'react'

import { BudgetFields, ScheduleFields } from './blueprint-fields'
import type { BlueprintCatalog } from './blueprint-types'
import { timezoneChoices } from './configuration-presets'
import { OperationFields, PlanForm, TopicField } from './plan-form'
import { PlanReadiness } from './plan-readiness'
import { PlanSave } from './plan-save'
import { PlanSection } from './plan-section'
import { ReviewPolicySettings } from './review-policy'
import { SimplePlan } from './simple-plan'
import { Problem } from './simple-problem'
import type { Policy } from './types'
import { useOwnerContext } from './use-owner-context'
import { usePlanEditor } from './use-plan-editor'
import { Experience } from './web-automation/report'
import { currentWorkspaceLink, guardWorkspaceChange, workspaceLink } from './workspace-navigation'
import { chooseScope, type OperationScope, scopePath } from './workspace-state'
import { WritingTrial } from './writing-trial'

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
    <p className="text-xs text-muted-foreground">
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
          busy={editor.busy}
          catalog={catalog}
          change={change}
          onPending={setPending}
          policy={policy}
          saved={catalog.policy}
          simple={simple}
          toggle={() => {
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
                  <PlanForm catalog={catalog} change={change} hideTopic navigate={navigate} policy={policy} />
                </fieldset>
              </TabsContent>
              <TabsContent className="space-y-5" forceMount hidden={tab !== 'operations'} value="operations">
                <DailyOptions ctx={ctx} editor={editor} first={first} owner={owner} policy={policy} scope={scope} />
              </TabsContent>
            </Tabs>
          </div>
        )}
        {(simple || tab === 'content') && (
          <ModelSummary catalog={catalog} change={change} navigate={navigate} policy={policy} simple={simple} />
        )}
        <div hidden={!simple && tab === 'operations'}>
          <WritingTrial
            ctx={ctx}
            navigate={navigate}
            policy={policy}
            ready={catalog.model_ready}
            scope={scope}
            version={catalog.version}
          />
        </div>
        {catalog.draft?.version === catalog.version && (
          <Button onClick={() => change(catalog.draft!.policy)} variant="outline">
            恢复之前保存的配置草稿
          </Button>
        )}
        {preview?.readiness && (
          <PlanSection hint={readinessHint(preview.readiness)} icon="check-all" title="运行条件">
            <PlanReadiness navigate={navigate} rows={preview.readiness} />
          </PlanSection>
        )}
        {preview?.blocking?.length ? <p role="alert">{preview.blocking.join('；')}</p> : null}
        <section className="space-y-3 border-t border-(--ui-stroke-tertiary) pt-4">
          <PlanSave
            {...editor}
            enabled={catalog.policy.enabled}
            first={first}
            paused={catalog.policy.paused}
            pending={pending}
          />
        </section>
      </div>
      {error && <Problem error={error} navigate={navigate} />}
      {notice && <p role="status">{notice}</p>}
      <Button
        hidden={simple}
        onClick={() => navigate(scope ? workspaceLink('history', scope) : currentWorkspaceLink('history', owner))}
        variant="link"
      >
        执行记录与临时任务
      </Button>
    </section>
  )
}

function readinessHint(rows: Record<string, { selected: boolean; ready: boolean; waiting_upstream?: boolean }>) {
  const active = Object.values(rows).filter(row => row.selected)
  const missing = active.filter(row => !row.ready).length

  if (missing) {
    return missing + ' 项待补充'
  }

  if (active.some(row => row.waiting_upstream)) {
    return '等待资料'
  }

  return active.length ? '已就绪' : '尚未选择任务'
}

interface PlanModeProps {
  catalog: BlueprintCatalog
  saved: Policy
  simple: boolean
  policy: Policy
  change: (value: Policy) => void
  busy: boolean
  onPending: (pending: boolean) => void
  toggle: () => void
}

function PlanMode({ catalog, saved, simple, policy, change, busy, toggle, onPending }: PlanModeProps) {
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto flex min-w-0 items-center gap-2 text-lg font-semibold">
          <Codicon className="text-primary" name="calendar" size={20} />
          <span className="truncate" title={saved.topic}>{saved.topic || '新建计划'}</span>
          <Badge variant={saved.enabled && !saved.paused ? 'success' : 'muted'}>
            {saved.paused ? '已暂停' : saved.enabled ? '已启用' : '未启用'}
          </Badge>
        </h2>
      </div>
      <fieldset className="min-w-0" disabled={busy}>
        <TopicField catalog={catalog} change={change} policy={policy} />
      </fieldset>
      <SimplePlan busy={busy} change={change} onPending={onPending} policy={policy} />
      <div className="border-t border-(--ui-stroke-tertiary) pt-3">
        <Button aria-expanded={!simple} onClick={toggle} variant="outline">
          <Codicon name="settings-gear" />
          {simple ? '更多设置' : '收起更多设置'} <Codicon name={simple ? 'chevron-down' : 'chevron-up'} />
        </Button>
      </div>
    </>
  )
}

interface SummaryProps {
  catalog: BlueprintCatalog
  policy: Policy
  navigate: (path: string) => void
}

function ModelSummary({
  catalog,
  policy,
  navigate,
  change,
  simple
}: SummaryProps & { change: (value: Policy) => void; simple: boolean }) {
  if (simple) {
    return catalog.model_ready === false ? (
      <Button onClick={() => navigate('/settings?tab=providers')} variant="link">
        连接文字模型
      </Button>
    ) : null
  }

  if (!catalog.model_hints && !policy.modules.content) {
    return null
  }

  return (
    <details className="space-y-2">
      <summary>启动条件与费用</summary>
      <p>
        文字模型 ·{' '}
        {catalog.model_ready === false ? '请先配置' : catalog.model_ready ? '已配置，尚未试连' : '请确认所选服务可用'}
      </p>
      {policy.modules.content && (
        <p>
          封面评审 · {catalog.model_hints?.vision ? '已指定视觉模型' : '请确认模型具备看图能力，无法评审时请人工核对'}
        </p>
      )}
      {policy.modules.content && policy.image_mode !== 'basic' && (
        <p>图片生成 · {catalog.model_hints?.image ? '已指定生图模型' : '未指定独立生图模型，可以选用本地模板'}</p>
      )}
      <p>
        授权素材 {catalog.assets.filter(a => a && !a.revoked).length} 项。配置检查不会调用模型。手动测试连接时可能计费。
      </p>
      {policy.modules.content && policy.image_mode !== 'basic' && (
        <Button onClick={() => change({ ...policy, image_mode: 'basic' })} variant="link">
          选用本地模板
        </Button>
      )}
      <Button onClick={() => navigate('/settings?tab=providers')} variant="link">
        查看模型连接
      </Button>
    </details>
  )
}

interface DailyOptionsProps extends Props {
  first: boolean
  editor: ReturnType<typeof usePlanEditor>
  policy: Policy
}

function DailyOptions({ ctx, owner, scope, first, editor, policy }: DailyOptionsProps) {
  const { change } = editor

  return (
    <>
      <fieldset className="min-w-0 space-y-4" disabled={editor.busy}>
        <legend className="sr-only">工作方式与权限</legend>
        <OperationFields change={change} inboxes={editor.catalog?.inbox_options}
          inboxIssues={editor.catalog?.inbox_issues} policy={policy} />
      </fieldset>
      <div>
        <PlanSection
          hint={[
            policy.work_start && [policy.work_start, policy.work_end].join(' – '),
            policy.draft_goal && '每天 ' + policy.draft_goal + ' 篇'
          ]
            .filter(Boolean)
            .join(' · ')}
          icon="clock"
          title="时区与截止日期"
        >
          <ScheduleSummary
            label={first ? '新计划预览' : editor.canSaveSettings ? '修改预览' : '已保存设置'}
            policy={policy}
          />
          <fieldset className="min-w-0" disabled={editor.busy}>
            <ScheduleFields hideWindow onChange={change} policy={policy} />
          </fieldset>
        </PlanSection>
        <PlanSection icon="graph" title="每日额度">
          <fieldset className="min-w-0" disabled={editor.busy}>
            <BudgetFields onChange={change} policy={policy} />
          </fieldset>
        </PlanSection>
        <PlanSection hint={policy.manual_confirmation ? '逐篇人工确认' : '单独保存'} icon="checklist" title="稿件审核">
          {policy.manual_confirmation && <p>当前需逐篇人工确认。关闭人工确认后，以下策略才会生效。</p>}
          <ReviewPolicySettings ctx={ctx} onDirty={editor.reviewChanged} />
        </PlanSection>
        <PlanSection icon="history" title="网页操作记录与经验">
          <fieldset className="min-w-0" disabled={editor.busy}>
            <Experience
              api={(path, body) =>
                ctx.rest(scope ? scopePath(path, scope) : path, { owner, method: body ? 'POST' : 'GET', body })
              }
            />
          </fieldset>
        </PlanSection>
      </div>
    </>
  )
}
