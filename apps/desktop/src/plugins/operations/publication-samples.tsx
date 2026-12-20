import { Button, formatTimestamp, type host, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

interface Counts {
  likes?: number
  saves?: number
  comments?: number
}

interface PhoneShare {
  id: string
  phone: number
  source: 'share'
  counts: Counts
  observed_at: string | null
  shared_at: string
  received_at: string
}

export interface WebMetrics {
  phone_shares?: PhoneShare[]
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

function SharedCounts({ share, current, onWithdraw, disabled }: {
  share: PhoneShare
  current?: Counts
  onWithdraw: () => void
  disabled: boolean
}) {
  const [confirming, setConfirming] = useState(false)
  const { counts } = share
  const names = { likes: '点赞', saves: '收藏', comments: '评论' }

  const differences = (Object.keys(names) as (keyof Counts)[])
    .filter(key => current?.[key] != null && counts[key] != null && current[key] !== counts[key])
    .map(key => names[key])

  return (
    <li className="space-y-1 py-2">
      <p className="font-medium">手机 {share.phone} · 分享计数 · {share.observed_at ? '原文标注 ' + formatTimestamp(share.observed_at) : '采样时间未注明'}</p>
      <p>点赞 {counts.likes ?? '未提供'} · 收藏 {counts.saves ?? '未提供'} · 评论 {counts.comments ?? '未提供'}</p>
      <p className="text-xs text-muted-foreground">手机接收 {formatTimestamp(share.shared_at)} · 电脑登记 {formatTimestamp(share.received_at)}</p>
      {differences.length > 0 && <p>与最近网页采样不同的项目有{differences.join('、')}。请核对采样时间和统计口径。</p>}
      {confirming ? (
        <div className="flex flex-wrap items-center gap-2">
          <span>清除本条手机读数？网页记录会保留。</span>
          <Button disabled={disabled} onClick={() => setConfirming(false)} size="sm" variant="ghost">取消</Button>
          <Button disabled={disabled} onClick={onWithdraw} size="sm" variant="outline">确认撤回</Button>
        </div>
      ) : <Button disabled={disabled} onClick={() => setConfirming(true)} size="sm" variant="link">撤回这条分享</Button>}
    </li>
  )
}

export function PublicationSamples({ ctx, owner, identity, metrics, reload }: Props) {
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')

  const request = async (operation: 'sample' | 'withdraw-sample', body: { id: string } | { note_id: string }) => {
    setSending(true)
    setError('')

    try {
      await ctx.rest('/actions/' + identity + '/' + operation, { method: 'POST', owner, body })
      reload()
    } catch (reason) { setError(String(reason)) }
    finally { setSending(false) }
  }

  return (
    <section aria-label="作品公开数据" className="space-y-1 border-t pt-2">
      <div className="flex flex-wrap items-center gap-2">
        <strong>小红书网页 · 作品累计数据</strong>
        <Button disabled={sending || readingMetrics(metrics)} onClick={() => void request('sample', { note_id: metrics.note_id })} size="sm" variant="outline">
          读取公开数据
        </Button>
        {metrics.phone_shares && <Button disabled={sending} onClick={reload} size="sm" variant="link">刷新手机分享</Button>}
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
      {Boolean(metrics.phone_shares?.length) && <>
        <p className="pt-2 text-xs text-muted-foreground">手机分享来自选中的文本，未经平台验证。仅供对照，不与网页计数相加。</p>
        <ul className="divide-y">
          {metrics.phone_shares?.map(share => <SharedCounts current={metrics.samples[0]?.counts} disabled={sending}
            key={share.id} onWithdraw={() => void request('withdraw-sample', { id: share.id })} share={share} />)}
        </ul>
      </>}
    </section>
  )
}
