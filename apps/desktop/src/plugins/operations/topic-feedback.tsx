import { Button, host, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { type MetricSample, SampleTime } from './metric-samples'

const directions = [
  { id: 'extend', label: '继续深挖' },
  { id: 'reframe', label: '换个角度' },
  { id: 'avoid', label: '减少同类' }
] as const

interface Reading extends MetricSample {
  day: string
  name: string
  definition: string
  window_hours: number
  unit: string
  value: number | null
  conflict: boolean
}

interface PublishedPost {
  key: string
  day: string
  title: string
  direction: typeof directions[number]['id'] | ''
  revision: number
  metrics?: Reading[]
  origin: { business_id: string; topic_id: string; action_id: string }
}

interface Props {
  ctx: PluginContext
  onChange: () => void
  supplied?: Record<string, number>
}

function openPublication({ business_id, topic_id, action_id }: PublishedPost['origin']) {
  const query = new URLSearchParams({ tab: 'published', record: action_id, business_id, topic_id })

  host.navigate(`/content?${query}`)
}

function readingValue(reading: Reading) {
  if (reading.conflict) { return '同一时刻读数冲突，待核对' }

  return reading.value === null ? '缺少读数' : `${reading.value}${reading.unit}`
}

function PostReadings({ metrics }: { metrics?: Reading[] }) {
  if (!metrics?.length) { return null }

  return <ul aria-label="原稿公开指标" className="space-y-1 text-xs text-muted-foreground">
    {metrics.map(item => <li className="break-words" key={JSON.stringify([item.name, item.definition, item.unit, item.window_hours])}>
      <span className="text-foreground">{item.name} · {readingValue(item)}</span>
      <span> · {item.window_hours} 小时 · {item.day} · {item.definition}</span>
      <SampleTime sample={item} />
    </li>)}
  </ul>
}

export function TopicFeedback({ ctx, onChange, supplied }: Props) {
  const [open, setOpen] = useState(false)
  const [items, setItems] = useState<PublishedPost[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function refresh(post?: PublishedPost, direction: PublishedPost['direction'] = '') {
    if (busy) { return }
    setBusy(true)
    setError('')
    setNotice('')

    try {
      const data = await ctx.rest<{ items: PublishedPost[] }>('/topics/feedback', post
        ? { method: 'POST', body: { key: post.key, revision: post.revision, direction } }
        : undefined)

      setItems(data.items)

      if (post) {
        setNotice(direction ? '已保存，下次生成选题时提供给选题助手。' : '已撤回这篇作品的选题反馈。')
        onChange()
      }
    } catch (reason) {
      setItems([])
      setError(String(reason) + (post ? ' 请先刷新作品核对保存结果。' : ''))
    } finally {
      setBusy(false)
    }
  }

  return <section aria-label="发布后的选题反馈" className="space-y-2">
    <div className="flex flex-wrap items-center gap-2">
      <Button aria-expanded={open} disabled={busy} onClick={() => {
        setOpen(!open)

        if (!open) { void refresh() }
      }} size="sm" variant="outline">{open ? '收起选题反馈' : '根据已发布作品调整选题'}</Button>
      {open && <Button disabled={busy} onClick={() => void refresh()} size="sm" variant="ghost">刷新作品</Button>}
    </div>
    {open && <>
      <p className="text-xs text-muted-foreground">从本主题最近 15 条已发布记录中，选择当前小红书账号已核实的作品。下次选题时，所选方向会附在查重标题旁。保存不调用模型，不改已指定选题、稿件或排期。</p>
      {items.some(post => post.metrics?.length) && <p className="text-xs text-muted-foreground">每篇最多展示三项原稿公开指标，供你判断方向。此处的读数不会随选题反馈发给模型。</p>}
      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      {busy && <p className="text-xs" role="status">正在核对作品…</p>}
      {!error && !busy && !items.length && <p className="text-sm text-muted-foreground">暂无可反馈作品。请确认当前账号已登录，作品已核实发布。</p>}
      {items.map(post => <div aria-label={post.title} className="space-y-1.5 border-b py-2" key={post.key} role="group">
        <div className="flex flex-wrap items-baseline gap-2 text-sm">
          <strong className="min-w-0 break-words">{post.title}</strong>
          <span className="text-xs text-muted-foreground">运营日 {post.day}</span>
          <Button onClick={() => openPublication(post.origin)} size="sm" variant="link">查看原发布记录</Button>
          {post.direction && supplied?.[post.key] === post.revision && <span className="text-xs text-muted-foreground">本批选题已提供</span>}
        </div>
        <PostReadings metrics={post.metrics} />
        <div className="flex flex-wrap gap-1">
          {directions.map(({ id, label }) => <Button aria-pressed={post.direction === id} disabled={busy || post.direction === id}
            key={id} onClick={() => void refresh(post, id)} size="sm" variant={post.direction === id ? 'default' : 'outline'}>{label}</Button>)}
          {post.direction && <Button disabled={busy} onClick={() => void refresh(post)} size="sm" variant="ghost">撤回反馈</Button>}
        </div>
      </div>)}
      {notice && <p className="text-xs" role="status">{notice}</p>}
    </>}
  </section>
}
