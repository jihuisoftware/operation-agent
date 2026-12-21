import { Button, formatTimestamp, host, Input, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { UNVERIFIED_HISTORY_PATH, WORKSPACES_PATH } from './workspace-navigation'
import { type OperationScope, scopePath } from './workspace-state'

interface Group {
  platform: string
  kind: string
  total: number
  claimed: number
  confirmed: number
  confirmed_claimed: number
  success_ratio: number | null
  unresolved: number
  unresolved_ratio: number
  queued: number
  executing: number
  blocked: number
  cancelled: number
  failed: number
  submitted: number
  unknown: number
  takeover: number
  content_pending: number
  not_found: number
  direct: number
  late: number
  manual: number
  page: number
  checks: number
  first_check_median_seconds: number | null
}

interface NotificationStep {
  platform: string
  step: string
  requested: number
  claimed: number
  attempts: number
  checks: number
  pending: number
  confirmed: number
  verified_by_check: number
  queued: number
  executing: number
  blocked: number
  cancelled: number
  absent: number
  success_ratio: number | null
}

interface Pending {
  total: number
  untimed: number
  oldest: { id: string; seconds: number } | null
}

interface PublicationDay {
  total: number
  admitted: number
  not_admitted: number
  confirmed: number
  admitted_ratio: number | null
  all_ratio: number | null
  offline: number
  waiting: number
  rescheduled: number
  cancelled: number
  capacity: number
  blocked: number
  safety: number
  takeover: number
  queued: number
  executing: number
  submitted: number
  unknown: number
  failed: number
  missing: number
  content_pending: number
  not_found: number
  oldest: { id: string; at: string; reason: string } | null
}

interface PhoneReplies {
  transferred?: number
  activity: {
    involved: number
    assigned: number
    requested: number
    displayed: number
    returned: number
    reported: number
    verified: number
    input_verified: number
    held: number
  }
  pending: Pending
}

interface Report extends OperationScope {
  phone_replies?: PhoneReplies
  day: string
  as_of: string
  pending: Pending
  groups: Group[]
  scheduled_publications?: PublicationDay
  notifications?: { pending: Pending; groups: NotificationStep[] }
}

export interface Timing {
  seconds: number | null
  first_check_seconds: number | null
}

const platforms: Record<string, string> = {
  xiaohongshu: '小红书', zhihu: '知乎', weibo: '微博', bilibili: 'B 站', wechat: '微信公众号', douyin: '抖音'
}

const actions: Record<string, string> = {
  publish: '图文发布', reply: '评论回复', comment: '主动评论', follow: '回关', dm: '私信', like: '点赞'
}

const percent = new Intl.NumberFormat('zh-CN', { style: 'percent', maximumFractionDigits: 1 })

function duration(seconds: number) {
  if (seconds < 1) {return '不足 1 秒'}

  if (seconds < 60) {return Math.floor(seconds) + ' 秒'}

  if (seconds < 3600) {return Math.floor(seconds / 60) + ' 分钟'}

  return (seconds / 3600).toLocaleString('zh-CN', { maximumFractionDigits: 1 }) + ' 小时'
}

export function WaitTime({ timing }: { timing?: Timing | null }) {
  if (timing === undefined) {return null}

  return (
    <p className="text-sm text-muted-foreground">
      {timing?.seconds == null ? '缺少起始时间' : '已等待 ' + duration(timing.seconds)} · {' '}
      {timing?.first_check_seconds == null ? '尚无首次核对时间' : '首次核对用时 ' + duration(timing.first_check_seconds)}
    </p>
  )
}

function Counts({ row }: { row: Group }) {
  const name = (platforms[row.platform] || '其他平台') + ' · ' + (actions[row.kind] || '其他动作')
  const share = (count: number) => `${count}（${percent.format(count / row.total)}）`

  return (
    <tr className="border-t align-top">
      <th className="p-2 font-medium" scope="row">{name}</th>
      <td className="p-2">
        {row.success_ratio === null ? '尚未领取' : `${row.confirmed_claimed} / ${row.claimed}（${percent.format(row.success_ratio)}）`}
      </td>
      <td className="p-2">{row.unresolved} / {row.total}（{percent.format(row.unresolved_ratio)}）</td>
      <td className="p-2">
        {row.first_check_median_seconds === null ? '暂无计时' : duration(row.first_check_median_seconds) + ' · ' + row.checks + ' 条'}
      </td>
      <td className="p-2">
        <details>
          <summary className="cursor-pointer">已确认 {row.confirmed} 条</summary>
          <div className="mt-1 min-w-48 space-y-1 text-xs text-muted-foreground">
            <p>直接回执 {row.direct} · 迟到回执 {row.late} · 网页核对 {row.page} · 人工确认 {row.manual}</p>
            <p>已提交待核对 {row.submitted} · 结果未知 {share(row.unknown)}</p>
            <p>平台已发布但内容待核 {row.content_pending} · 未找到作品 {row.not_found}</p>
            <p>排队 {row.queued} · 执行中 {row.executing} · 失败 {row.failed} · 取消 {share(row.cancelled)}</p>
            <p>受阻 {share(row.blocked)} · 收到接管或暂停信号 {share(row.takeover)}</p>
          </div>
        </details>
      </td>
    </tr>
  )
}

function PhoneCounts({ report }: {report: Report}) {
  const data = report.phone_replies

  if (!data) {return null}
  const {activity, pending} = data

  if (!activity.involved && !activity.held && !pending.total && !data.transferred) {return null}
  const oldest = pending.oldest

  return <section aria-label="手机协作回复" className="space-y-2 border-t pt-3">
    <h3 className="font-medium">手机协作回复 · 当日涉及 {activity.involved} 条评论</h3>
    <p>手机接手 {activity.assigned} 条 · 交还网页 {activity.returned} 条 · 截至该日仍在接手 {activity.held} 条</p>
    <p>请求预览 {activity.requested} 条 · 核实手机已显示 {activity.displayed} 条</p>
    <p>网页核实 {activity.verified} 条 · 其中按手机输入核实 {activity.input_verified} 条 · 人工登记 {activity.reported} 条</p>
    <p className="text-xs text-muted-foreground">各项按原评论去重，不能相加。手机显示和人工登记不计为网页核实或自动回复成功。</p>
    <p>当前仍由手机接手 {pending.total} 条{pending.untimed > 0 && ` · 其中 ${pending.untimed} 条缺少起始时间`}</p>
    {!!data.transferred && <p>迁移的手机回复待核对 {data.transferred} 条，请在对应业务点「查看迁移记录」。
      <Button onClick={() => host.navigate(WORKSPACES_PATH)} size="sm" variant="link">打开业务与主题</Button>
    </p>}
    {oldest && <p>最长已等待 {duration(oldest.seconds)}
      <Button onClick={() => host.navigate(scopePath('/interactions?tab=messages&record=' + encodeURIComponent(oldest.id), report))}
        size="sm" variant="link">查看接手最久的评论</Button>
    </p>}
  </section>
}

function NotificationCounts({ report }: { report: Report }) {
  const data = report.notifications

  if (!data) {return null}

  const { total, untimed, oldest } = data.pending

  return (
    <section aria-label="通知审批动作" className="space-y-2 border-t pt-3">
      <h3 className="font-medium">通知审批动作 · 全部日期待核对 {total} 项</h3>
      {untimed > 0 && <p>{untimed} 项缺少起始时间</p>}
      {oldest && (
        <p>
          最长已等待 {duration(oldest.seconds)}
          <Button onClick={() => host.navigate(scopePath('/interactions?tab=messages&record=' + encodeURIComponent(oldest.id), report))} size="sm" variant="link">
            核对原通知
          </Button>
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        按批准后首次发起执行的日期分组。同一通知的点赞、回复或回关分别统计。重新执行或只读核对不会增加批准动作数。
      </p>
      {!data.groups.length && <p>该日没有发起执行的通知审批动作。</p>}
      {data.groups.map(row => (
        <details className="space-y-1" key={row.platform + ':' + row.step}>
          <summary className="cursor-pointer">
            <span>{platforms[row.platform] || '其他平台'} · {actions[row.step]}</span>
            <span className="ml-2">已确认 {row.confirmed} 项 · 待核对 {row.pending} 项</span>
          </summary>
          <p>{row.requested} 项批准动作，发起执行 {row.attempts} 次，只读核对 {row.checks} 次</p>
          <p>已领取 {row.claimed} 项 · 确认率 {row.success_ratio === null ? '暂无样本' : percent.format(row.success_ratio)} · 其中核对后确认 {row.verified_by_check} 项</p>
          <p>排队 {row.queued} · 执行中 {row.executing} · 受阻 {row.blocked} · 取消 {row.cancelled} · 已核实未生效 {row.absent}</p>
        </details>
      ))}
    </section>
  )
}

const waitingReasons: Record<string, string> = {
  offline: '执行器离线', takeover: '人工接管', safety: '安全拦截', blocked: '发布受阻', waiting: '等待调度'
}

function PublicationCounts({ report }: { report: Report }) {
  const data = report.scheduled_publications

  if (!data?.total) { return null }

  const { oldest } = data
  const rate = (value: number | null) => value === null ? '暂无样本' : percent.format(value)
  const share = (count: number) => `${count}（${rate(count / data.total)}）`

  return (
    <section aria-label="到期发布排期" className="space-y-2">
      <h3 className="font-medium">小红书图文 · 到期 {data.total} 项 · 未入队 {data.not_admitted} 项</h3>
      <p>全部到期确认率 {rate(data.all_ratio)}（{data.confirmed} / {data.total}） · 入队后确认率 {rate(data.admitted_ratio)}（{data.confirmed} / {data.admitted}）</p>
      {oldest && (
        <p className="flex flex-wrap items-center gap-2">
          最早未入队 · {formatTimestamp(oldest.at)} · {waitingReasons[oldest.reason] || '请核对排期'}
          <Button onClick={() => host.navigate(scopePath('/content?tab=drafts&record=' + encodeURIComponent(oldest.id), report))} size="sm" variant="link">
            查看原稿
          </Button>
        </p>
      )}
      <details className="space-y-1">
        <summary className="cursor-pointer">到期排期明细</summary>
        <p>等待调度 {data.waiting} · 离线 {data.offline} · 到期后改期 {data.rescheduled} · 等待额度 {data.capacity}</p>
        <p>受阻 {share(data.blocked)} · 安全拦截 {data.safety} · 收到接管或暂停信号 {share(data.takeover)}</p>
        <p>排队 {data.queued} · 执行中 {data.executing} · 取消 {share(data.cancelled)} · 失败 {data.failed}</p>
        <p>已提交待核对 {data.submitted} · 结果未知 {share(data.unknown)} · 平台已发布但内容待核 {data.content_pending} · 未找到作品 {data.not_found}</p>
        {data.missing > 0 && <p>缺少关联动作 {data.missing} 项</p>}
        <p className="text-xs text-muted-foreground">
          按主题时区的预定发布日期统计。到期后改期保留原时段，新时段到期后另计。同一时段重试只计一次。受阻包括离线和安全拦截，接管信号可与其他状态重叠。旧版已覆盖的排期可能缺失。
        </p>
      </details>
    </section>
  )
}

function Results({ report }: { report: Report }) {
  const { total, untimed, oldest } = report.pending

  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <strong>本主题全部日期待核对 {total} 条</strong>
        {untimed > 0 && <span>{untimed} 条缺少起始时间</span>}
        {oldest && (
          <>
            <span>已计时记录最长等待 {duration(oldest.seconds)}</span>
            <Button onClick={() => host.navigate(scopePath(UNVERIFIED_HISTORY_PATH + '&record=' + encodeURIComponent(oldest.id), report))} size="sm" variant="link">
              查看等待最久的记录
            </Button>
          </>
        )}
      </div>
      <p>动作日期 {report.day} · 统计于 {formatTimestamp(report.as_of)}</p>
      <PublicationCounts report={report} />
      {report.groups.length ? (
        <div className="overflow-x-auto">
          <table className="w-full text-left">
            <thead>
              <tr>
                {['平台与动作', '已确认 / 已领取', '待核对 / 全部', '首次核对中位时延', '结果明细'].map(title => (
                  <th className="p-2" key={title} scope="col">{title}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {report.groups.map(row => <Counts key={row.platform + ':' + row.kind} row={row} />)}
            </tbody>
          </table>
        </div>
      ) : <p>该日暂无已登记的动作。</p>}
      <p className="text-xs text-muted-foreground">
        动作表按登记日期统计当前结果。一次动作多次尝试只计一条。表中确认率只计算执行器已领取的动作。首次核对从进入待核对开始，到首次领取核对任务或人工确认结束。单独审批的通知和未入队排期另计。
      </p>
      <NotificationCounts report={report} />
      <PhoneCounts report={report} />
    </>
  )
}

export function ExecutionQuality({ ctx }: { ctx: PluginContext }) {
  const [open, setOpen] = useState(false)
  const [day, setDay] = useState('')
  const [revision, refresh] = useState(0)
  const [report, setReport] = useState<Report>()
  const [error, setError] = useState('')

  useEffect(() => {
    if (!open) {return}
    let active = true

    setReport(undefined)
    setError('')
    void ctx.rest<Report>('/execution-quality?' + new URLSearchParams({ day }))
      .then(result => { if (active) { setReport(result) } })
      .catch(reason => { if (active) { setError(String(reason)) } })

    return () => { active = false }
  }, [ctx, day, open, revision])

  return (
    <details className="mx-4 mt-3 space-y-3 border-b pb-3 text-sm" onToggle={event => setOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer font-medium">动作结果与核对时延</summary>
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-2">
          动作日期
          <Input onChange={event => setDay(event.target.value)} type="date" value={day || report?.day || ''} />
        </label>
        <Button disabled={!day} onClick={() => setDay('')} size="sm" variant="ghost">今天</Button>
        <Button onClick={() => refresh(n => n + 1)} size="sm" variant="outline">刷新统计</Button>
      </div>
      {error && <p role="alert">无法加载动作统计。{error}</p>}
      {open && !report && !error && <p role="status">正在核对执行记录…</p>}
      {report && <Results report={report} />}
    </details>
  )
}
