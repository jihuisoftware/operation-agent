import { Badge, Button, Codicon, Input, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { TopicFeedback } from './topic-feedback'
import { TopicTraining } from './topic-training'
import type { TopicReference } from './training/types'

interface Topic {
  title: string
  reason: string
  source_ids: string[]
  trial?: TopicReference
  origin?: string
  score?: number
  scores?: Record<string, number>
}
interface ScoreDimension {
  key: string
  label: string
  max: number
}
interface TopicCatalog {
  version: number
  day: string
  scope_topic: string
  brief_id: string | null
  candidates: Topic[]
  selected: Topic | null
  score_dimensions?: ScoreDimension[]
  feedback_versions?: Record<string, number>
  feedback_stale?: boolean
}

function TopicScore({ topic, dimensions }: { topic: Topic; dimensions?: ScoreDimension[] }) {
  const { score, scores } = topic

  if (!dimensions?.length) { return null }

  if (score == null || !scores) {
    return <p className="text-xs text-muted-foreground">暂无完整评分</p>
  }

  return <details className="text-xs tabular-nums">
    <summary className="cursor-pointer font-medium">推荐分 {score} / 100</summary>
    <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-muted-foreground">
      {dimensions.map(({ key, label, max }) => <li key={key}>{label} {scores[key]} / {max}</li>)}
    </ul>
  </details>
}

export function TopicsPanel({ ctx }: { ctx: PluginContext }) {
  const [data, setData] = useState<TopicCatalog | null>(null)
  const [title, setTitle] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [pending, setPending] = useState(false)
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    let disposed = false
    let busy = false

    const refresh = async () => {
      if (busy) { return }
      busy = true

      try {
        const next = await ctx.rest<TopicCatalog>('/topics')

        if (!disposed) { setData(next); setError('') }
      } catch (error) {
        if (!disposed) { setError(String(error)) }
      } finally { busy = false }
    }

    void refresh()
    const timer = setInterval(() => { if (!document.hidden) { void refresh() } }, 5000)

    return () => { disposed = true; clearInterval(timer) }
  }, [ctx, revision])

  const choose = async (choice: { title: string } | { candidate_index: number; brief_id: string | null }) => {
    if (!data) { return }
    setPending(true)
    setError('')

    try {
      const selected = await ctx.rest<Topic>('/topics/select', { method: 'POST', body: { ...choice, version: data.version } })
      setData({ ...data, selected })
      setRevision(value => value + 1)
      setNotice('已保存。下一次内容生产使用此题目；已有草稿不会被改写。')
    } catch (error) { setError(String(error)) }
    finally { setPending(false) }
  }

  const generate = async (force: boolean) => {
    if (!data || pending) { return }
    setPending(true)
    setError('')

    try {
      const result = await ctx.rest<{ state: string; detail: string }>('/topics/generate', {
        method: 'POST', body: { version: data.version, request_id: crypto.randomUUID(), force }, timeoutMs: 1_800_000
      })

      if (result.state === 'failed' || result.state === 'paused') { setError(result.detail) }
      else { setNotice(result.detail) }

      setRevision(value => value + 1)
    } catch (error) { setError(String(error)) }
    finally { setPending(false) }
  }

  return <section aria-label="选题管理" className="max-w-4xl space-y-5">
    <header className="flex items-center justify-between"><h2 className="flex items-center gap-2 text-lg font-semibold"><Codicon name="lightbulb" />选题管理</h2>
      <Button onClick={() => setRevision(value => value + 1)} variant="ghost">刷新选题</Button></header>
    {error && <p className="text-destructive" role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {!data && !error && <p>正在读取选题…</p>}
    {data && <>
      <p className="text-xs text-muted-foreground">{data.day} · 运营主题：{data.scope_topic || '未设置'}</p>
      <div className="space-y-3 rounded-lg bg-muted/30 p-4">
        <label className="grid gap-2">手动指定选题<Input maxLength={200} onChange={e => setTitle(e.target.value)} placeholder="例如：小户型厨房如何用 300 元改善收纳" value={title} /></label>
        <Button disabled={pending || !title.trim()} onClick={() => void choose({ title })}>使用这个选题</Button>
        <p className="text-xs text-muted-foreground">指定题目不会立即生产或发布；生成内容仍需可追溯来源。</p>
      </div>
      <div className="flex flex-wrap items-center gap-2"><Badge>当前选题</Badge><strong>{data.selected?.title || (data.candidates[0]?.title || '尚未确定')}</strong>
        <span className="text-xs text-muted-foreground">{data.selected ? '用户已指定' : data.candidates.length ? '默认使用首个推荐' : '可手动输入，或单独执行选题策划'}</span></div>
      <h3 className="font-medium">自动推荐</h3>
      <TopicFeedback ctx={ctx} onChange={() => setRevision(value => value + 1)} supplied={data.feedback_versions} />
      {data.feedback_stale && <p className="text-sm" role="status">本批选题参考的反馈已变化或原作不可用。已停用自动推荐，请重新生成选题。已指定的题目保持不变。</p>}
      <div className="flex flex-wrap gap-2">
        <Button disabled={pending} onClick={() => void generate(false)}>生成选题（优先复用）</Button>
        <Button disabled={pending} onClick={() => void generate(true)} variant="outline">重新生成选题</Button>
      </div>
      <p className="text-xs text-muted-foreground">输入未变化时优先复用今天的结果；重新生成会再次调用模型并计入正常预算。已指定的选题与已有草稿保持不变。</p>
      {data.candidates.some(topic => topic.score != null) &&
        <p className="text-xs text-muted-foreground">推荐分由 AI 根据本轮资料评估，仅用于排序。展开分数可查看各项得分。</p>}
      {!data.candidates.length && !data.feedback_stale && <p className="text-muted-foreground">暂无候选。采集并整理归类后，需执行独立的“选题策划”模块。</p>}
      {data.candidates.map((topic, index) => <article className="space-y-2 border-b pb-4" key={`${data.brief_id}:${index}`}>
        <div className="flex items-center justify-between gap-3"><h4 className="min-w-0 break-words font-medium">{index + 1}. {topic.title}</h4>
          <Button disabled={pending} onClick={() => void choose({ candidate_index: index, brief_id: data.brief_id })} variant="outline">选用</Button></div>
        <TopicScore dimensions={data.score_dimensions} topic={topic} />
        <p className="text-sm text-muted-foreground">{topic.reason || '依据本批来源整理'}</p>
        {topic.trial && <TopicTraining ctx={ctx} disabled={pending || !!error} key={topic.trial.review}
          reference={topic.trial} sources={topic.source_ids} title={topic.title} />}
        <details className="text-xs text-muted-foreground"><summary className="cursor-pointer">来源依据 · {topic.source_ids.length} 条</summary>
          <p className="break-all select-text">{topic.source_ids.join('、')}</p></details>
      </article>)}
    </>}
  </section>
}
