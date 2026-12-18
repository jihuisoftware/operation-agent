import { Button, formatTimestamp, host, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

export interface PriorPublication {
  id: string
  state: string
  created?: string
  business_id?: string
  topic_id?: string
  other_topic?: boolean
  image_count?: number
  images_changed?: boolean
}

export interface VerificationHold {
  state: 'awaiting_verification'
  conflict: PriorPublication
  detail: string
  revision: number
}

interface Props {
  ctx: PluginContext
  hold: VerificationHold
  title: string
  images: number
}

export function reviewError(reason: unknown) {
  const message = reason instanceof Error ? reason.message : String(reason)
  const detail = message.match(/"detail"\s*:\s*("(?:[^"\\]|\\.)*")/u)?.[1]
  const text = detail ? String(JSON.parse(detail)) : message

  if (/同一内容仍有未核对结果|相同内容已发布/.test(text)) {
    return '发现同文发布记录，请到「发布记录」核对原帖，避免重复发布。'
  }

  return /[\u4e00-\u9fff]/u.test(text) ? text : '请求未完成，请检查连接后重试。'
}

const labels: Record<string, string> = {
  cleared: '确认未发布', queued: '等待发布', executing: '正在发布', published: '已发布', confirmed: '已确认发布',
  unknown: '结果未知', submitted: '已提交待核对', failed: '失败待核对', cancelled: '已取消待核对'
}

export function PublicationConflict({ ctx, hold, title, images }: Props) {
  const [checking, setChecking] = useState(false)
  const [notice, setNotice] = useState('')
  const prior = hold.conflict
  const params = new URLSearchParams({ tab: 'published', record: prior.id })

  if (prior.business_id) { params.set('business_id', prior.business_id) }

  if (prior.topic_id) { params.set('topic_id', prior.topic_id) }

  const check = async () => {
    setChecking(true)
    setNotice('')

    try {
      const result = await ctx.rest<{ command_id?: string }>(`/actions/${encodeURIComponent(prior.id)}/check`, { method: 'POST' })

      setNotice(result.command_id ? '已请求只读核对，请在原发布记录查看结果。' : '请查看原发布记录，确认核对结果。')
    } catch (reason) {
      setNotice(reviewError(reason))
    } finally {
      setChecking(false)
    }
  }

  return <section aria-label="同文发布核对" className="space-y-2 rounded-lg bg-muted px-4 py-3 text-sm">
    <p role="status">《{title}》已审核，暂未排期。{hold.detail}</p>
    <p className="text-muted-foreground">
      原发布记录{prior.created && ` · ${formatTimestamp(prior.created)}`} · {labels[prior.state] || '待核对'}
      {prior.image_count !== undefined &&
        (prior.images_changed ? ` · 配图有变化（原稿 ${prior.image_count} 张，本稿 ${images} 张）` : ' · 配图相同')}
    </p>
    <div className="flex flex-wrap gap-2">
      <Button onClick={() => host.navigate(`/content?${params}`)} size="sm" variant="outline">查看原发布记录</Button>
      {['submitted', 'unknown'].includes(prior.state) && !prior.other_topic &&
        <Button disabled={checking} onClick={() => void check()} size="sm" variant="outline">
          {checking ? '正在请求核对…' : '立即核对（不重发）'}
        </Button>}
    </div>
    {notice && <p role="status">{notice}</p>}
    {!['published', 'confirmed', 'cleared'].includes(prior.state) &&
      <p>确认原稿未发布后，在「发布排期」点击「重新检查并排期」。核对不会自动发布。</p>}
  </section>
}
