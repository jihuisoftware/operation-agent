import { Button, formatTimestamp, host, Input, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { UNVERIFIED_HISTORY_PATH } from './workspace-navigation'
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

interface Report extends OperationScope {
  day: string
  as_of: string
  pending: { total: number; untimed: number; oldest: { id: string; seconds: number } | null }
  groups: Group[]
}

export interface Timing {
  seconds: number | null
  first_check_seconds: number | null
}

const platforms: Record<string, string> = {
  xiaohongshu: '小红书', zhihu: '知乎', weibo: '微博', bilibili: 'B 站', wechat: '微信公众号', douyin: '抖音'
}

const actions: Record<string, string> = {
  publish: '图文发布', reply: '评论回复', comment: '主动评论', follow: '回关', dm: '私信'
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
        按动作登记日期统计当前结果。一次动作多次尝试只计一条。确认率只计算执行器已领取的动作。首次核对从进入待核对开始，到首次领取核对任务或人工确认结束。通知单独审批的命令与未入队计划不在统计内。
      </p>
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
