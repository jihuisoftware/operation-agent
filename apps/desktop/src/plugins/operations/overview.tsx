import {
  Badge,
  Button,
  Codicon,
  type CronBlueprintOwner,
  host,
  type PluginContext,
  RowButton,
  useValue
} from '@hermes/plugin-sdk'
import { useState } from 'react'
import { useSearchParams } from 'react-router'

import { ActivityTrend } from './activity-trend'
import { CoffeeDemo } from './coffee-demo'
import { DailyReportPage } from './daily-report-page'
import { $loginNavigation, $loginRequest, $loginWorker } from './login-state'
import { ModelActivity } from './overview-activity'
import { type OverviewData, useOverview } from './overview-data'
import { Empty, Open, Region, ReportTime, overviewRoutes as routes, Time } from './overview-ui'
import { PauseOriginLink } from './pause-details'
import { PlatformAppIcon } from './platform-app-icon'
import { RunRecord } from './run-record'
import { recentRunsLink, UNVERIFIED_HISTORY_PATH } from './workspace-navigation'
import { WorkspacePage } from './workspace-page'
import { $workspaces, ownerKey, scopePath } from './workspace-state'
import { WorkspaceSummary } from './workspace-summary'

export function OverviewPage({ ctx }: { ctx: PluginContext }) {
  const owner = useValue(host.state.requestOwner)
  const [params] = useSearchParams()

  const [demo, setDemo] = useState(false)

  if (demo) {
    return (
      <main className="h-full overflow-auto">
        <CoffeeDemo close={() => setDemo(false)} />
      </main>
    )
  }

  return (
    <WorkspacePage ctx={ctx} owner={owner}>
      {scoped =>
        params.get('tab') === 'reports' ? (
          <DailyReportPage ctx={scoped} initialRecord={params.get('record') || ''} key={params.get('record') || ''} />
        ) : (
          <OwnedOverview
            ctx={scoped}
            key={JSON.stringify([owner, params.get('business_id'), params.get('topic_id')])}
            owner={owner}
            showSummary={params.get('section') === 'workspace-summary'}
            startDemo={() => setDemo(true)}
            workspaceCtx={ctx}
          />
        )
      }
    </WorkspacePage>
  )
}

export function OwnedOverview({
  ctx,
  owner,
  startDemo,
  workspaceCtx = ctx,
  showSummary = false
}: {
  ctx: PluginContext
  owner: CronBlueprintOwner
  showSummary?: boolean
  startDemo?: () => void
  workspaceCtx?: PluginContext
}) {
  const { data, error, retry } = useOverview(ctx, owner)
  const workspaces = useValue($workspaces)
  const workspace = workspaces[ownerKey(owner)]

  const stopped = workspace?.catalog?.last_stop

  const selectedAccount = workspace?.catalog?.businesses.find(
    business => business.id === workspace.selected?.business_id
  )?.account

  return (
    <main aria-label="运营总览" className="@container h-full overflow-auto p-5 text-sm">
      <div className="mx-auto max-w-5xl space-y-5">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <h1 className="text-xl font-semibold">首页</h1>
            <Badge variant="muted">
              <Codicon name="account" />
              {owner.profile || 'default'}
            </Badge>
          </div>
          <div className="flex items-center gap-1">
            {data && (
              <Button
                onClick={() => host.navigate(data.scope ? scopePath('/operator', data.scope) : '/operator')}
                variant="outline"
              >
                <Codicon name="calendar" />
                工作计划
              </Button>
            )}
            <Button aria-label="刷新" onClick={retry} size="icon-sm" variant="ghost">
              <Codicon name="refresh" />
            </Button>
          </div>
        </header>
        {stopped && (
          <p role="status">
            最近停止「{stopped.name}」：已停排 {stopped.unscheduled} 篇，已撤销 {stopped.cancelled} 项，
            {stopped.unresolved} 项待核对
          </p>
        )}
        {showSummary && <WorkspaceSummary ctx={workspaceCtx} showAll />}
        {error && (
          <p className="text-destructive" role="alert">
            总览更新失败，已显示的数据可能过期。{error}
          </p>
        )}
        {!data && !error && (
          <p role="status">
            <Codicon name="loading" spinning /> 正在读取运营记录…
          </p>
        )}
        {data &&
          (!data.topic || data.version === 0 ? (
            <div className="space-y-3 py-8 text-center">
              <h2 className="text-lg font-semibold">还没有每日计划</h2>
              <p className="text-muted-foreground">设置主题和时间，选择让助手帮你写稿或处理互动。</p>
              <Button onClick={() => host.navigate(setupPath(data.scope ?? workspace?.selected))}>快速开始</Button>
            </div>
          ) : (
            <OverviewContent accountId={selectedAccount} ctx={ctx} data={data} owner={owner} />
          ))}
        {!showSummary && <WorkspaceSummary ctx={workspaceCtx} />}
        {startDemo && (
          <Button onClick={startDemo} variant="ghost">
            体验咖啡店演示
          </Button>
        )}
      </div>
    </main>
  )
}

function setupPath(scope: OverviewData['scope']) {
  const path = '/operator?view=settings'

  return scope ? scopePath(path, scope) : path
}

function OverviewContent({
  accountId,
  ctx,
  data,
  owner
}: {
  accountId?: string
  ctx: PluginContext
  data: OverviewData
  owner: CronBlueprintOwner
}) {
  return (
    <>
      <section aria-label="运营目标" className="space-y-3 border-b pb-4">
        <div className="flex flex-wrap items-center gap-2">
          <Codicon className="text-primary" name="target" size={22} />
          <h2 className="mr-auto text-lg font-medium">{data.topic || '设置你的运营主题'}</h2>
          <Badge variant={!data.enabled ? 'muted' : data.paused ? 'warn' : 'success'}>
            <Codicon name={!data.enabled ? 'circle-outline' : data.paused ? 'debug-pause' : 'play'} />
            {!data.enabled ? '未启用' : data.paused ? '已暂停' : '已启用'}
          </Badge>
          <Badge variant={data.online ? 'success' : 'warn'}>
            <Codicon name="device-desktop" />
            {data.online ? '桌面已连接' : '桌面未连接'}
          </Badge>
        </div>
        {data.goal && (
          <details className="space-y-2 text-xs text-muted-foreground">
            <summary className="cursor-pointer">查看运营目标</summary>
            <p className="whitespace-pre-wrap break-words">{data.goal}</p>
          </details>
        )}
      </section>
      <div className="grid items-start gap-4 @[50rem]:grid-cols-2">
        <Attention data={data} />
        <Schedule data={data} />
      </div>
      <Metrics data={data} />
      {data.trend && <ActivityTrend days={data.trend}/>}
      <div className="grid items-start gap-4 @[50rem]:grid-cols-2">
        <RecentRuns data={data} />
        <Publications data={data} />
        <Accounts accountId={accountId} data={data} owner={owner} />
        <Region icon="notebook" title="运营日报">
          {data.report?.day !== data.day && <p>今日日报尚未生成</p>}
          {data.report && (
            <div className="space-y-1">
              <p className="font-medium">{data.report.day} 运营日报</p>
              {data.report.headline && <p>{data.report.headline}</p>}
              <p className="text-xs text-muted-foreground">
                生成于 <ReportTime value={data.report.created} />
              </p>
            </div>
          )}
          <Open to={reportLink(data)}>
            {data.report?.day === data.day ? '查看今日日报' : data.report ? '查看最近日报' : '查看报告历史'}
          </Open>
        </Region>
      </div>
      <ModelActivity ctx={ctx} data={data} owner={owner} />
      <details className="space-y-2">
        <summary className="cursor-pointer text-muted-foreground">分析与行业结论</summary>
        <Region icon="graph" title="数据与行业分析" to="/analysis">
          {data.analysis?.length ? (
            data.analysis.map(item => (
              <div key={item.id}>
                <p>{item.detail}</p>
                <Time value={item.created} />
              </div>
            ))
          ) : (
            <Empty icon="graph">暂无分析报告</Empty>
          )}
          <Open to="/analysis?tab=industry">查看行业结论</Open>
        </Region>
      </details>
      <p className="text-xs text-muted-foreground">
        更新于 <ReportTime value={data.updated_at} />
      </p>
    </>
  )
}

function reportLink(data: OverviewData) {
  const path = data.report ? routes.reports + '&record=' + encodeURIComponent(data.report.id) : routes.reports

  return data.scope ? scopePath(path, data.scope) : path
}

function Metrics({ data }: { data: OverviewData }) {
  const metrics = [
    { label: '采集来源', value: data.counts.sources, icon: 'search', to: routes.sources },
    { label: '候选选题', value: data.counts.topics, icon: 'lightbulb', to: routes.topics },
    { label: '内容版本', value: data.counts.content, icon: 'file-media', to: '/content?tab=all' },
    { label: '平台已发布', value: data.counts.published, icon: 'send', to: '/content?tab=published' },
    {
      label: '确认互动',
      value: data.counts.interactions,
      icon: 'comment-discussion',
      to: '/interactions?tab=messages&state=flow_done'
    },
    { label: '模型调用', value: data.counts.model_calls, icon: 'sparkle', to: '/token-usage' }
  ]

  return (
    <section aria-label="今日成果" className="space-y-3">
      <div className="flex items-center justify-between">
        <h2 className="font-semibold">今日成果</h2>
        <span className="text-xs text-muted-foreground">{data.day}</span>
      </div>
      <div className="grid grid-cols-2 gap-1 rounded-xl bg-muted/40 p-2 @[28rem]:grid-cols-3 @[54rem]:grid-cols-6">
        {metrics.map(metric => (
          <RowButton
            aria-label={`查看${metric.label}`}
            className="min-w-0 space-y-1 rounded-lg p-3 text-left transition-colors hover:bg-background focus-visible:outline-2 focus-visible:outline-ring"
            key={metric.label}
            onClick={() =>
              host.navigate(data.scope && metric.to !== '/token-usage' ? scopePath(metric.to, data.scope) : metric.to)
            }
          >
            <div className="flex items-center justify-between text-primary">
              <span className="flex items-center gap-1.5 text-xs text-(--ui-text-secondary)">
                <Codicon name={metric.icon} />
                {metric.label}
              </span>
            </div>
            <p className="text-2xl font-semibold tabular-nums">{metric.value.toLocaleString()}</p>
          </RowButton>
        ))}
      </div>
      <p className="flex items-center gap-1 text-xs text-muted-foreground">
        <Codicon name="check" />
        来源正文已取得 {data.counts.sources_read} 条
      </p>
    </section>
  )
}

function Attention({ data }: { data: OverviewData }) {
  const rows = [
    { label: '结果待核对', count: data.pending.unverified, icon: 'inspect', to: UNVERIFIED_HISTORY_PATH },
    {
      label: '消息待人工',
      count: data.pending.inbox,
      icon: 'comment',
      to: '/interactions?tab=messages&state=attention'
    },
    { label: '内容待完善', count: data.pending.content, icon: 'edit', to: '/content?tab=needs_work' },
    {
      label: '今日失败任务',
      count: data.pending.failed_today,
      icon: 'error',
      to: `/cron?tab=history&historyView=operations.failed&day=${encodeURIComponent(data.day)}`
    }
  ]

  return (
    <Region icon="checklist" title="待处理事项">
      <div className="grid grid-cols-2 gap-x-4 gap-y-1">
        {rows.map(row => (
          <RowButton
            aria-label={`处理${row.label}`}
            className="flex min-w-0 items-center gap-2 rounded py-3 text-left hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
            key={row.label}
            onClick={() => host.navigate(data.scope ? scopePath(row.to, data.scope) : row.to)}
          >
            <Codicon className="text-muted-foreground" name={row.icon} />
            <span className="flex-1 text-xs">{row.label}</span>
            <Badge variant={row.count ? 'warn' : 'muted'}>{row.count}</Badge>
          </RowButton>
        ))}
      </div>
    </Region>
  )
}

function RecentRuns({ data }: { data: OverviewData }) {
  return (
    <Region icon="pulse" title="最近执行" to={recentRunsLink(data.scope)}>
      {!data.runs.length && <Empty icon="history">今日暂无执行记录</Empty>}
      {data.runs.slice(0, 3).map(run => (
        <RunRecord key={run.id} preview run={run}>
          <PauseOriginLink pause={run.pause} />
          <Open to={recentRunsLink(data.scope, run.id)}>完整执行记录</Open>
        </RunRecord>
      ))}
      {data.runs.length > 3 && (
        <Open to={recentRunsLink(data.scope)}>
          更多执行记录
          <Codicon name="arrow-right" />
        </Open>
      )}
    </Region>
  )
}

function Schedule({ data }: { data: OverviewData }) {
  return (
    <Region
      icon="calendar"
      title="每日运营安排"
      to={data.scope ? scopePath('/operator?view=week', data.scope) : '/operator?view=week'}
    >
      {!data.schedule.length && <Empty icon="calendar">暂无启用中的排期</Empty>}
      <ol className="space-y-3">
        {data.schedule.slice(0, 3).map((item, index) => (
          <li className="flex items-center gap-3" key={`${item.module}:${item.time}`}>
            <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-primary/10 text-xs text-primary">
              {index + 1}
            </span>
            <div>
              <p>{item.label}</p>
              <p className="text-xs text-muted-foreground">{item.time}</p>
            </div>
          </li>
        ))}
      </ol>
    </Region>
  )
}

function Publications({ data }: { data: OverviewData }) {
  return (
    <Region icon="send" title="今日平台已发布" to={data.scope ? scopePath('/content?tab=published',data.scope):'/content?tab=published'}>
      {!data.publications.length && <Empty icon="file-media">暂无平台确认发布</Empty>}
      {data.publications.map(item => (
        <details className="space-y-2" key={item.id}>
          <summary className="cursor-pointer font-medium">{item.title || '已发布内容'}</summary>
          {item.content_state && item.content_state !== 'matched' && item.state !== 'published' && (
            <p className="text-amber-600">平台已发布，图文一致性仍待核对；不会重复发布。</p>
          )}
          <p className="text-xs text-muted-foreground">
            账号：{item.account_id || '未记录'} · 动作创建于 <Time value={item.created} />
          </p>
          <p className="break-all text-xs select-text">{item.url || '未取得链接，请在执行记录查看核对证据。'}</p>
        </details>
      ))}
    </Region>
  )
}

function Accounts({ accountId, data, owner }: { accountId?: string; data: OverviewData; owner: CronBlueprintOwner }) {
  const current = useValue($loginWorker)
  const navigating = useValue($loginNavigation)
  const canAuthorize = !navigating
  const currentOwner = current?.owner

  const currentMatchesOwner =
    currentOwner &&
    currentOwner.connectionId === owner.connectionId &&
    (currentOwner.profile || 'default') === (owner.profile || 'default')

  const loginOwner = accountId
    ? { ...owner, account_id: accountId }
    : currentMatchesOwner
      ? currentOwner
      : { ...owner, account_id: accountId }

  return (
    <Region icon="account" title="账号登录" to="/accounts">
      <div className="space-y-3">
        {data.platforms.map(platform => {
          const attention = platform.account_mismatch || platform.observed_state === 'verification'
          const loggedIn = platform.state === 'logged_in' && !attention

          const label = platform.account_mismatch
            ? '账号不匹配'
            : attention
              ? '需验证'
              : loggedIn
                ? '已登录'
                : platform.state === 'logged_out'
                  ? '已退出或过期'
                  : '待检查'

          return (
            <div className="flex items-center justify-between gap-2" key={platform.id} title={platform.reason}>
              <span className="flex items-center gap-2">
                <PlatformAppIcon platform={platform.id} />
                {platform.name}
              </span>
              <span className="flex items-center gap-2">
                <Badge variant={loggedIn ? 'success' : attention ? 'warn' : 'muted'}>
                  <Codicon name={loggedIn ? 'check' : 'circle-outline'} />
                  {label}
                </Badge>
                <Button
                  aria-label={`${platform.name}${loggedIn ? '检查' : '重新授权'}`}
                  disabled={!canAuthorize}
                  onClick={() =>
                    $loginRequest.set({
                      owner: loginOwner,
                      platform: platform.id,
                      url: platform.url,
                      id: crypto.randomUUID()
                    })
                  }
                  size="sm"
                  variant="outline"
                >
                  {loggedIn ? '检查' : '重新授权'}
                </Button>
              </span>
            </div>
          )
        })}
      </div>
      {!data.platform_worker_online && (
        <p className="text-xs text-muted-foreground">桌面执行窗口未连接；连接后可在此直接重新授权。</p>
      )}
    </Region>
  )
}
