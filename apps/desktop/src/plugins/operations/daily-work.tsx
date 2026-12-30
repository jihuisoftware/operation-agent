import { Button, Codicon, host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useState } from 'react'
import { useSearchParams } from 'react-router'

import { AgendaPage } from './agenda-page'
import { ArchivedPlan } from './archived-plan'
import { OperatorPage } from './operator-page'
import { PlanEditor } from './plan-editor'
import { TodayTasks } from './today-tasks'
import { WorkTabs } from './work-navigation'
import { guardWorkspaceChange } from './workspace-navigation'
import { $workspaces, ownerKey } from './workspace-state'
import { WritingPreferences } from './writing-preferences'

const main = [
  ['plan', '今日日程'],
  ['week', '每周日历'],
  ['history', '执行历史']
] as const

const tools = [
  ['progress', '发稿进度'],
  ['settings', '编辑计划'],
  ['reports', '运营报告'],
  ['options', '业务设置'],
  ['all', '全部主题'],
  ['writing', '创作偏好', 'edit'],
  ['experience', '运营经验', 'bulb'],
  ['platforms', '平台研究', 'globe']
] as const

const views = [...main, ...tools]
export type PlanView = (typeof views)[number][0]

export function DailyWork({ ctx }: { ctx: PluginContext }) {
  const [showOptions, setOptions] = useState(false)
  const [params, setParams] = useSearchParams()
  const owner = useValue(host.state.requestOwner)
  const workspace = useValue($workspaces)[ownerKey(owner)]
  const scope = workspace?.selected
  const tab = views.find(([key]) => key === params.get('view'))?.[0] ?? 'plan'

  const archived =
    workspace?.catalog?.topics.some(t => t.id === scope?.topic_id && t.archived) ||
    workspace?.catalog?.businesses.some(b => b.id === scope?.business_id && b.archived)

  const select = (key: string) => {
    if (tab === key) {
      return
    }

    guardWorkspaceChange(owner, () =>
      setParams(old => {
        const next = new URLSearchParams(old)
        next.set('view', key)

        for (const field of ['record', 'feedback', 'planTab']) {
          next.delete(field)
        }

        return next
      })
    )
  }

  return (
    <div className="@container mx-auto w-full max-w-5xl pb-8">
      <header className="space-y-4 px-5 pt-5">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="mr-auto text-xl font-semibold tracking-tight">工作计划</h1>
          <Button
            onClick={() => select(tab === 'settings' ? 'plan' : 'settings')}
            variant={tab === 'settings' ? 'outline' : 'default'}
          >
            <Codicon name={tab === 'settings' ? 'arrow-left' : 'edit'} />
            {tab === 'settings' ? '返回日程' : '编辑计划'}
          </Button>
        </div>
        <WorkTabs
          current={tab}
          extra={
            tab === 'history' ? (
              <Button onClick={() => select('all')} size="sm" variant="ghost">
                全部主题记录
              </Button>
            ) : undefined
          }
          label="工作计划分类"
          select={select}
          tabs={main}
        />
      </header>
      {tab === 'plan' || tab === 'week' || tab === 'history' ? (
        <AgendaPage ctx={ctx} key={tab} scope={scope} select={select} view={tab} />
      ) : tab === 'settings' ? (
        archived ? (
          <ArchivedPlan ctx={ctx} scope={scope} />
        ) : (
          <>
            <PlanEditor
              ctx={ctx}
              initialTab={params.get('planTab') === 'operations' ? 'operations' : 'content'}
              owner={owner}
              scope={scope}
            />
            <details
              className="mx-5 border-t border-(--ui-stroke-tertiary) py-4"
              onToggle={e => setOptions(e.currentTarget.open)}
            >
              <summary className="cursor-pointer text-sm font-medium">业务目标与采集设置</summary>
              {showOptions && <OperatorPage ctx={ctx} tab="options" />}
            </details>
          </>
        )
      ) : tab === 'writing' ? (
        <WritingPreferences ctx={ctx} />
      ) : tab === 'progress' ? (
        <div className="p-5">
          <TodayTasks ctx={ctx} />
        </div>
      ) : (
        <OperatorPage
          ctx={ctx}
          onSetup={() => select('settings')}
          record={params.get('record')}
          tab={tab === 'all' ? 'plan' : tab}
          topicFeedback={params.get('feedback') === 'topic'}
        />
      )}
    </div>
  )
}
