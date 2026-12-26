import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import type { Experience } from './experience-entry'
import { reviewError } from './publication-conflict'

export interface ComparisonBasis {
  day: string
  platform: string
  account_id: string
  name: string
  definition: string
  unit: string
  window_hours: number
  sample_size: number
  missing: number
  conflicts: number
}

interface Preview extends ComparisonBasis {
  comparison?: string
  evidence?: { content_id: string; title?: string; value: number; source: string; observed_at?: string }[]
  text?: string
}

interface Props {
  row: Experience
  ctx: PluginContext
  change: (action: string, fields?: Record<string, string>) => Promise<void>
}

export function BasisSummary({ basis }: { basis: ComparisonBasis }) {
  return (
    <p className="break-words text-sm text-muted-foreground">
      {basis.day} · {basis.platform} · {basis.account_id} · {basis.name}（{basis.definition}） · 观察{' '}
      {basis.window_hours} 小时
      <span className="block">
        有效 {basis.sample_size} 篇 · 缺失 {basis.missing} 篇 · 其中冲突 {basis.conflicts} 篇
      </span>
    </p>
  )
}

function Result({ preview, accept }: { preview: Preview; accept: (token: string) => void }) {
  const token = preview.comparison

  return (
    <section aria-label="最新指标对比" className="space-y-2">
      <BasisSummary basis={preview} />
      {token ? (
        <>
          <p>{preview.text}</p>
          <ol className="space-y-1 text-sm">
            {preview.evidence?.map(entry => (
              <li className="break-words" key={entry.content_id}>
                {entry.title || entry.content_id} · {entry.value}
                {preview.unit} · {entry.source}
                {entry.observed_at && (
                  <time dateTime={entry.observed_at}> · {new Date(entry.observed_at).toLocaleString('zh-CN')}</time>
                )}
              </li>
            ))}
          </ol>
          {preview.sample_size > 6 && <p>仅列出前 6 篇，计算包含全部有效样本。</p>}
          <p className="text-sm text-muted-foreground">
            排序只能说明观察结果。更新后保留旧版历史，原采纳决定和试验建议不再沿用，需重新决定是否采用。
          </p>
          <Button onClick={() => accept(token)} size="sm">
            更新为观察中
          </Button>
        </>
      ) : (
        <p>同口径下至少两篇作品有有效读数时才能更新。请先补充数据或核对冲突。</p>
      )}
    </section>
  )
}

export function DailyComparison({ row, ctx, change }: Props) {
  const [preview, setPreview] = useState<Preview>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const active = useRef<AbortController | null>(null)
  useEffect(() => {
    setPreview(undefined)
    setBusy(false)
    setError('')

    return () => active.current?.abort()
  }, [ctx, row.id, row.revision])

  async function load() {
    if (active.current && !active.current.signal.aborted) {
      return
    }

    const request = new AbortController()
    active.current = request
    setBusy(true)
    setError('')
    setPreview(undefined)

    try {
      const result = await ctx.rest<Preview>(
        '/operator/experiences/' + encodeURIComponent(row.id) + '/comparison?revision=' + row.revision
      )

      if (!request.signal.aborted) {
        setPreview(result)
      }
    } catch (reason) {
      if (!request.signal.aborted) {
        setError(reviewError(reason))
      }
    } finally {
      if (!request.signal.aborted) {
        setBusy(false)
        active.current = null
      }
    }
  }

  function accept(comparison: string) {
    setPreview(undefined)
    void change('refresh_metrics', { comparison })
  }

  return (
    <div className="w-full space-y-2">
      <Button disabled={busy} onClick={() => void load()} size="sm" variant="outline">
        {busy ? '核对中…' : '核对最新读数'}
      </Button>
      {error && <p role="alert">{error}</p>}
      {preview && <Result accept={accept} preview={preview} />}
    </div>
  )
}
