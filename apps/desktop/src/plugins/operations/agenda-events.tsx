import { Button, Codicon } from '@hermes/plugin-sdk'
import type { ReactNode } from 'react'

import { type Agenda, outcome, planned, reason, type Receipt, type Run, taskTitle } from './agenda-model'
import { PlatformAppIcon } from './platform-app-icon'
import { platforms } from './pull-platforms'

export interface AgendaActions {
  go: (path: string) => void
  record: (id: string) => void
  post: (path: string, body: Record<string, unknown>, success: string) => void
  busy: boolean
}

export function ReceiptLine({ receipt, actions }: { receipt: Receipt; actions?: AgendaActions }) {
  const { platform, count, partial, code, error } = receipt
  const failed = Boolean(error || code || partial)
  const auth = /AUTH_REQUIRED|登录已失效|重新登录/.test(code + ' ' + error)
  const name = platforms[platform] || platform
  const issue = partial ? '部分栏目没读到' : reason(error || code || '') || '未能读取通知'

  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
      <PlatformAppIcon compact platform={platform} />
      <span>{name}</span>
      {count !== null && <span className="text-(--ui-green)">已读取 {count} 条</span>}
      {failed && <span className="text-(--ui-orange)">{issue}</span>}
      {failed && actions && (
        <Button
          disabled={actions.busy}
          onClick={() =>
            auth
              ? actions.go('/accounts')
              : actions.post('/messages/sync-notifications', { platform }, name + '通知已重新接收，可在互动中查看。')
          }
          size="sm"
          variant="outline"
        >
          {auth ? '检查登录' : '重新接收' + name + '通知'}
        </Button>
      )}
    </div>
  )
}

const destinations: Record<string, string[]> = {
  content: ['查看稿件', '/content?tab=drafts'],
  peer_study: ['查看研究结果', '/materials?tab=peer-study'],
  research: ['查看素材', '/materials?tab=sources'],
  topics: ['查看选题', '/content?tab=topics'],
  publish: ['查看发布结果', '/content?tab=published'],
  report: ['查看日报', '/analysis?tab=reports'],
  dm: ['查看通知', '/interactions?tab=messages'],
  comments: ['查看评论', '/interactions?tab=comment']
}

function NextStep({ run, data, actions }: { run: Run; data: Agenda; actions: AgendaActions }) {
  if (run.day !== data.today || data.archived || data.business_paused) {
    return null
  }

  if (run.resume_revision && planned(data, run.day) && data.online && data.open) {
    return (
      <Button
        disabled={actions.busy}
        onClick={() =>
          actions.post(
            '/runs/' + encodeURIComponent(run.id) + '/resume',
            { request_id: crypto.randomUUID(), expected_revision: run.resume_revision },
            '已请求继续研究。'
          )
        }
        size="sm"
        variant="outline"
      >
        继续研究
      </Button>
    )
  }

  if (run.receipts.some(r => r.code || r.error || r.partial)) {
    return null
  }

  let target = run.state === 'completed' ? destinations[run.stage] : undefined

  if (run.state !== 'completed' && run.state !== 'running') {
    if (/登录已失效|AUTH_REQUIRED|重新登录/.test(run.detail)) {
      target = ['检查登录', '/accounts']
    } else if (/预算|用量上限|额度不足/.test(run.detail)) {
      target = ['查看用量', '/token-usage']
    } else if (run.stage === 'publish') {
      target = destinations.publish
    } else if (/桌面未接收|网页导航失败/.test(run.detail) && !data.online) {
      target = ['检查连接', '/accounts']
    } else if (['failed', 'paused', 'needs_attention'].includes(run.state)) {
      return (
        <Button onClick={() => actions.record(run.id)} size="sm" variant="outline">
          查看执行记录
        </Button>
      )
    }
  }

  if (!target) {
    return null
  }

  const [label, path] = target

  return (
    <Button onClick={() => actions.go(path)} size="sm" variant="outline">
      {label}
    </Button>
  )
}

export function RunEvent({
  run,
  data,
  actions,
  children,
  readOnly = false
}: {
  run: Run
  data: Agenda
  actions: AgendaActions
  children?: ReactNode
  readOnly?: boolean
}) {
  const state = outcome(run)
  const done = state === '已完成'
  const muted = run.state === 'skipped' || run.state === 'cancelled'

  const color = done
    ? 'text-(--ui-green)'
    : muted
      ? 'text-muted-foreground'
      : run.state === 'running'
        ? 'text-primary'
        : 'text-(--ui-orange)'

  const brief = reason(run.detail)
  const canAct = !readOnly && run.day === data.today && planned(data, run.day)

  return (
    <article className="flex min-w-0 flex-wrap items-start gap-x-3 gap-y-2 text-sm [overflow-wrap:anywhere]">
      <div className="min-w-[min(100%,15rem)] flex-1 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-medium">{taskTitle(run.stage, run.label)}</h3>
          <span className={'inline-flex items-center gap-1 rounded bg-current/5 px-1.5 py-0.5 text-xs ' + color}>
            <Codicon name={done ? 'check' : muted ? 'dash' : run.state === 'running' ? 'sync' : 'warning'} />
            {state}
          </span>
        </div>
        {run.receipts.map((receipt, index) => (
          <ReceiptLine actions={canAct ? actions : undefined} key={index} receipt={receipt} />
        ))}
        {!run.receipts.length && brief && brief !== state && <p className="text-(--ui-text-secondary)">{brief}</p>}
        {run.receipts.length > 0 && !done && !run.receipts.some(r => r.code || r.partial || r.error) && (
          <p className="text-(--ui-text-secondary)">{brief || '后续处理没有完成。'}</p>
        )}
        <details className="text-xs text-muted-foreground">
          <summary className="w-fit cursor-pointer hover:text-foreground">执行详情</summary>
          <div className="mt-2 space-y-1 rounded-md bg-muted/50 p-3">
            <p className="whitespace-pre-wrap">{run.detail || '没有补充信息'}</p>
            {run.receipts.map(
              (r, i) =>
                r.error && (
                  <p key={i}>
                    {platforms[r.platform] || r.platform} · {r.error}
                  </p>
                )
            )}
            {children}
            <Button onClick={() => actions.record(run.id)} size="sm" variant="link">
              打开原始记录
            </Button>
          </div>
        </details>
      </div>
      {!readOnly && <NextStep actions={actions} data={data} run={run} />}
    </article>
  )
}
