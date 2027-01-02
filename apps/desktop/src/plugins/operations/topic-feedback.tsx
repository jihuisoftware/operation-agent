import { Button, host, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { PostReadings, type Reading } from './publication-readings'

const directions = [
  { id: 'extend', label: '继续深挖' },
  { id: 'reframe', label: '换个角度' },
  { id: 'avoid', label: '减少同类' }
] as const

const automatic = [
  ['auto_views', '浏览量'],
  ['auto_likes', '点赞数'],
  ['auto_comments', '评论数'],
  ['auto_shares', '分享数'],
  ['auto_favorites', '收藏数']
] as const

interface Comparison {
  name: string
  value?: number
  median?: number
  peers?: { title: string; day: string; value: number }[]
  reason?: string
  direction: 'extend' | 'reframe' | ''
}

interface PublishedPost {
  key: string
  day: string
  title: string
  direction: (typeof directions)[number]['id'] | (typeof automatic)[number][0] | ''
  revision: number
  metrics?: Reading[]
  site_name?: string
  comparison?: Comparison
  reference?: string
  origin: { business_id: string; topic_id: string } & ({ action_id: string } | { site: string })
}

interface Props {
  ctx: PluginContext
  onChange: () => void
  supplied?: Record<string, number>
}

function openPublication(origin: PublishedPost['origin']) {
  const { business_id, topic_id } = origin

  const query = new URLSearchParams(
    'site' in origin
      ? { tab: 'distribution', platform: origin.site, business_id, topic_id }
      : { tab: 'published', record: origin.action_id, business_id, topic_id }
  )

  host.navigate(`/content?${query}`)
}

interface ComparisonProps {
  post: PublishedPost
  busy: boolean
  choose: (direction: PublishedPost['direction']) => void
}

function ComparisonResult({ result }: { result: Comparison }) {
  const peers = result.peers ?? []

  return (
    <div className="space-y-1 text-xs text-muted-foreground">
      <p>
        24 小时{result.name} ·{' '}
        {result.value !== undefined && result.median !== undefined && (
          <>
            本篇 {result.value} · 此前三篇中位数 {result.median} ·{' '}
          </>
        )}
        {result.reason || directions.find(d => d.id === result.direction)?.label}
      </p>
      {!!peers.length && (
        <details>
          <summary className="cursor-pointer py-1">查看对比依据 · {peers.length} 篇</summary>
          <p>按首次核实时间从近到远排列，同一原稿的多个版本只算一篇。以下标题和读数仅供本地核对。</p>
          <ol aria-label={`对比作品的 24 小时${result.name}`} className="mt-2 space-y-1">
            {peers.map(({ title, day, value }, index) => (
              <li className="flex items-baseline gap-2" key={`${day}-${index}`}>
                <time className="shrink-0 tabular-nums" dateTime={day}>{day}</time>
                <span className="min-w-0 flex-1 break-words text-foreground">{title}</span>
                <span className="shrink-0 tabular-nums">{value}</span>
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  )
}

function ComparisonOptions({ post, busy, choose }: ComparisonProps) {
  const result = post.comparison

  return (
    <>
      <details className="text-xs">
        <summary className="cursor-pointer py-1">按 24 小时数据调整</summary>
        <p className="my-1 text-muted-foreground">
          选一项，与本站同账号、同类型的前三篇有效作品比较。首次核实后 24
          小时的累计值高于中位数时继续深挖，低于时换个角度。持平或缺数时不调整。只用已采样的数据，不会额外打开网页。
        </p>
        <div className="flex flex-wrap gap-1">
          {automatic.map(([key, label]) => (
            <Button
              aria-pressed={post.direction === key}
              disabled={busy || post.direction === key}
              key={key}
              onClick={() => choose(key)}
              size="sm"
              variant={post.direction === key ? 'default' : 'outline'}
            >
              {label}
            </Button>
          ))}
        </div>
      </details>
      {result && <ComparisonResult result={result} />}
    </>
  )
}

export function TopicFeedback({ ctx, onChange, supplied }: Props) {
  const [open, setOpen] = useState(false)
  const [items, setItems] = useState<PublishedPost[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function refresh(post?: PublishedPost, direction: PublishedPost['direction'] = '') {
    if (busy) {
      return
    }

    setBusy(true)
    setError('')
    setNotice('')

    try {
      const data = await ctx.rest<{ items: PublishedPost[] }>(
        '/topics/feedback',
        post ? { method: 'POST', body: { key: post.key, revision: post.revision, direction } } : undefined
      )

      setItems(data.items)

      if (post) {
        setNotice(
          direction.startsWith('auto_')
            ? '已保存，下次生成选题时将核对同类作品的读数。'
            : direction
              ? '已保存，下次生成选题时提供给选题助手。'
              : '已撤回这篇作品的选题反馈。'
        )
        onChange()
      }
    } catch (reason) {
      setItems([])
      setError(String(reason) + (post ? ' 请先刷新作品核对保存结果。' : ''))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="发布后的选题反馈" className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          aria-expanded={open}
          disabled={busy}
          onClick={() => {
            setOpen(!open)

            if (!open) {
              void refresh()
            }
          }}
          size="sm"
          variant="outline"
        >
          {open ? '收起选题反馈' : '根据已发布作品调整选题'}
        </Button>
        {open && (
          <Button disabled={busy} onClick={() => void refresh()} size="sm" variant="ghost">
            刷新作品
          </Button>
        )}
      </div>
      {open && (
        <>
          <p className="text-xs text-muted-foreground">
            小红书和跨平台分发各展示最多 15
            条已核实的作品。保存后，下次选题时提供标题和方向。保存不调用模型，不改已指定选题、稿件或排期。
          </p>
          {items.some(post => post.metrics?.length) && (
            <p className="text-xs text-muted-foreground">同一篇稿件按站点分别核对，原始读数不会随反馈发给模型。</p>
          )}
          {error && (
            <p className="text-sm text-destructive" role="alert">
              {error}
            </p>
          )}
          {busy && (
            <p className="text-xs" role="status">
              正在核对作品…
            </p>
          )}
          {!error && !busy && !items.length && (
            <p className="text-sm text-muted-foreground">暂无可反馈作品。请确认当前账号已登录，作品已核实发布。</p>
          )}
          {items.map(post => (
            <div
              aria-label={post.site_name ? post.site_name + ' · ' + post.title : post.title}
              className="space-y-1.5 border-b py-2"
              key={post.key}
              role="group"
            >
              <div className="flex flex-wrap items-baseline gap-2 text-sm">
                <strong className="min-w-0 break-words">{post.title}</strong>
                <span className="text-xs text-muted-foreground">{post.site_name || '小红书'}</span>
                <span className="text-xs text-muted-foreground">运营日 {post.day}</span>
                <Button onClick={() => openPublication(post.origin)} size="sm" variant="link">
                  {post.site_name ? '查看分发记录' : '查看原发布记录'}
                </Button>
                {post.direction && supplied?.[post.reference || post.key] === post.revision && (
                  <span className="text-xs text-muted-foreground">本批选题已提供</span>
                )}
              </div>
              <PostReadings metrics={post.metrics} />
              {post.site_name && (
                <ComparisonOptions busy={busy} choose={direction => void refresh(post, direction)} post={post} />
              )}
              <div className="flex flex-wrap gap-1">
                {directions.map(({ id, label }) => (
                  <Button
                    aria-pressed={post.direction === id}
                    disabled={busy || post.direction === id}
                    key={id}
                    onClick={() => void refresh(post, id)}
                    size="sm"
                    variant={post.direction === id ? 'default' : 'outline'}
                  >
                    {label}
                  </Button>
                ))}
                {post.direction && (
                  <Button disabled={busy} onClick={() => void refresh(post)} size="sm" variant="ghost">
                    撤回反馈
                  </Button>
                )}
              </div>
            </div>
          ))}
          {notice && (
            <p className="text-xs" role="status">
              {notice}
            </p>
          )}
        </>
      )}
    </section>
  )
}
