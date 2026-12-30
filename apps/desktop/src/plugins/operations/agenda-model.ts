import type { PlanTask } from './operator-tasks'
import { webProblem } from './simple-problem'

export interface Receipt {
  platform: string
  count: number | null
  code?: string
  error?: string
  partial?: boolean
}

export interface Run {
  id: string
  stage: string
  day: string
  time: string
  label: string
  state: string
  detail: string
  receipts: Receipt[]
  resume_revision?: number
}

export interface Agenda {
  epoch: number
  tasks: PlanTask[]
  replaced: boolean
  days: string[]
  today: string
  topic: string
  runs: Run[]
  releases: { id: string; day: string; time: string; title: string }[]
  waiting: number
  window: string[]
  modules: string[]
  configured: boolean
  enabled: boolean
  archived: boolean
  business_paused: boolean
  online: boolean
  open: boolean
  deadline: string
  drafts: number
  goal: number
  comments: number
  comment_limit: number
  published: number
  publish_limit: number
  next_poll?: string
  interval: number
  timezone: string
  version: number
}

const titles: Record<string, string> = {
  peer_study: '查看同类账号的作品',
  topics: '挑选写作选题',
  dm: '接收互动通知',
  follow: '检查是否需要回关',
  research: '收集写作素材',
  organize: '整理素材',
  content: '撰写新稿',
  comments: '主动评论',
  publish: '发布图文',
  report: '生成日报',
  content_repair: '修改稿件',
  analytics: '分析数据',
  industry: '分析行业动态'
}

export const taskTitle = (stage: string, fallback: string) => titles[stage] || fallback

const states: Record<string, string> = {
  completed: '已完成',
  skipped: '已跳过',
  failed: '失败',
  paused: '已暂停',
  running: '进行中',
  needs_attention: '待确认',
  cancelled: '已取消',
  interrupted: '已中断',
  ready: '待执行',
  handled: '已处理',
  expired: '已过期',
  superseded: '已替换'
}

export function outcome(run: Run) {
  const receiptFailed = run.receipts.some(r => r.error || r.code || r.partial)
  const read = run.receipts.some(r => r.count !== null)

  if (receiptFailed && read) {
    return '部分完成'
  }

  if (receiptFailed && run.state === 'completed') {
    return '未读全'
  }

  if (run.state === 'paused' && /桌面未接收任务/.test(run.detail)) {
    return '未开始'
  }

  return states[run.state] || '待确认'
}

export function reason(raw: string) {
  const problem = webProblem(raw)

  if (problem) {
    return problem
  }

  if (/登录已失效|AUTH_REQUIRED|重新登录/.test(raw)) {
    return '需要重新登录平台账号。'
  }

  if (/没有.*研究|缺少.*研究|研究.*(没有|未完成|不足|为空)|暂无.*研究/.test(raw)) {
    return '还没有可用的研究结果。'
  }

  if (/没有新通知|没有新增通知|暂无新通知/.test(raw)) {
    return '没有新通知。'
  }

  if (/超时|timeout/i.test(raw)) {
    return '等待响应超时，尚未确认结果。'
  }

  if (/Error|Traceback|https?:|[{}]|[A-Za-z_]{10}/i.test(raw) || raw.length > 70) {
    return ''
  }

  return raw
}

export function duration(minutes: number) {
  return minutes % 60 === 0 ? minutes / 60 + ' 小时' : minutes + ' 分钟'
}

export function planned(data: Agenda, day: string) {
  return (
    data.enabled &&
    !(data.replaced && day === data.today) &&
    day >= data.today &&
    (!data.deadline || day <= data.deadline)
  )
}

export function statusText(data: Agenda) {
  if (data.archived) {
    return '已归档'
  }

  if (data.business_paused) {
    return '业务已暂停'
  }

  if (!data.configured) {
    return '计划未开启'
  }

  if (data.deadline && data.deadline < data.today) {
    return '计划已结束'
  }

  return data.enabled ? '计划已开启' : '计划已暂停'
}

export function hasIssue(run: Run) {
  return (
    ['paused', 'failed', 'interrupted', 'needs_attention'].includes(run.state) ||
    run.receipts.some(receipt => receipt.partial || receipt.error || receipt.code)
  )
}

export function rowsFor(data: Agenda, day: string, tasks: PlanTask[], issuesOnly: boolean) {
  const runs = data.runs.filter(r => r.day === day && (!issuesOnly || hasIssue(r)))
  const untimed = tasks.filter(task => !runs.some(r => r.id === task.run_id))
  const rows = runs.map(run => ({ time: run.time, id: run.id, run, task: tasks.find(t => t.run_id === run.id) }))

  const releases = (issuesOnly || day < data.today ? [] : data.releases)
    .filter(r => r.day === day)
    .map(release => ({ time: release.time, id: release.id, release }))

  return { untimed, timed: [...rows, ...releases].sort((a, b) => a.time.localeCompare(b.time)) }
}
