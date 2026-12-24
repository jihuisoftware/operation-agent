import { Button, host, type PluginContext } from '@hermes/plugin-sdk'
import { useSearchParams } from 'react-router'

import { OperatorPage } from './operator-page'
import { TodayTasks } from './today-tasks'
import { currentWorkspaceLink, guardWorkspaceChange } from './workspace-navigation'
import { WritingPreferences } from './writing-preferences'

const views = {
  plan: '今日安排',
  progress: '进度与排期',
  writing: '创作偏好',
  experience: '偏好与经验',
  platforms: '平台研究'
}

export type PlanView = keyof typeof views

export function DailyWork({ ctx }: { ctx: PluginContext }) {
  const [params, setParams] = useSearchParams()
  const view = params.get('view') || 'plan'
  const tab: PlanView = Object.hasOwn(views, view) ? (view as PlanView) : 'plan'

  return (
    <div className="mx-auto max-w-5xl">
      <header className="flex flex-wrap items-center gap-3 p-5 pb-2">
        <h1 className="mr-auto text-xl font-semibold">工作计划</h1>
        <Button onClick={() => host.navigate(currentWorkspaceLink('plan'))} variant="outline">
          调整每日安排
        </Button>
        <Button onClick={() => host.navigate('/cron?tab=queue')} variant="ghost">
          运行详情
        </Button>
      </header>
      <nav aria-label="工作计划分类" className="flex flex-wrap gap-1 px-5">
        {Object.entries(views).map(([key, title]) => (
          <Button
            aria-pressed={key === tab}
            key={key}
            onClick={() =>
              guardWorkspaceChange(host.state.requestOwner.get(), () =>
                setParams(old => {
                  const next = new URLSearchParams(old)
                  next.set('view', key)
                  next.delete('record')
                  next.delete('feedback')

                  return next
                })
              )
            }
            size="sm"
            variant={key === tab ? 'secondary' : 'ghost'}
          >
            {title}
          </Button>
        ))}
      </nav>
      {tab === 'writing' ? (
        <WritingPreferences ctx={ctx} />
      ) : tab === 'progress' ? (
        <div className="p-5">
          <TodayTasks ctx={ctx} />
        </div>
      ) : (
        <OperatorPage
          ctx={ctx}
          record={params.get('record')}
          tab={tab}
          topicFeedback={params.get('feedback') === 'topic'}
        />
      )}
    </div>
  )
}
