import { Button, formatTimestamp, type host, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

interface Counts {
  likes?: number
  saves?: number
  comments?: number
}

export interface WebMetrics {
  note_id: string
  status: 'idle' | 'queued' | 'running' | 'measured' | 'unavailable'
  samples: { observed_at: string; received_at: string; counts: Counts }[]
}

interface Props {
  ctx: PluginContext
  owner: ReturnType<typeof host.state.requestOwner.get>
  identity: string
  metrics: WebMetrics
  reload: () => void
}

export function readingMetrics(metrics?: WebMetrics | null) {
  return metrics?.status === 'queued' || metrics?.status === 'running'
}

export function PublicationSamples({ ctx, owner, identity, metrics, reload }: Props) {
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')

  const measure = async () => {
    setSending(true)
    setError('')

    try {
      await ctx.rest('/actions/' + identity + '/sample', { method: 'POST', owner, body: { note_id: metrics.note_id } })
      reload()
    } catch (reason) { setError(String(reason)) }
    finally { setSending(false) }
  }

  return (
    <section aria-label="作品公开数据" className="space-y-1 border-t pt-2">
      <div className="flex flex-wrap items-center gap-2">
        <strong>小红书网页 · 作品累计数据</strong>
        <Button disabled={sending || readingMetrics(metrics)} onClick={() => void measure()} size="sm" variant="outline">
          读取公开数据
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        点击后在运营窗口打开原帖一次，仅记录公开计数。未读到的值留空，累计数不计作当日新增。
      </p>
      {error && <p role="alert">{error}</p>}
      {readingMetrics(metrics) && <p role="status">{metrics.status === 'queued' ? '已排队读取原帖' : '正在核对作品与公开计数'}</p>}
      {metrics.status === 'unavailable' && <p role="status">本次没有取得可核对的读数。请检查运营窗口和原作品后重试。</p>}
      {metrics.samples.map(({ observed_at, counts }, index) => (
        <p key={observed_at + index}>
          {index === 0 ? '最近采样' : '上次采样'} · {formatTimestamp(observed_at)} · 点赞 {counts.likes ?? '未读到'} · 收藏 {counts.saves ?? '未读到'} · 评论 {counts.comments ?? '未读到'}
        </p>
      ))}
    </section>
  )
}
