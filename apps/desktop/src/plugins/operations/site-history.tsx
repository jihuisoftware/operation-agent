import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router'

import { type Release, Releases } from './site-release-list'
import { SourcePagination } from './source-pagination'
import { scopePath } from './workspace-state'

const captions = {
  all: '全部',
  pending: '待执行与进行中',
  attention: '待处理',
  published: '已核实',
  cancelled: '已取消'
}

interface History {
  counts: Record<string, number>
  items: Release[]
  sites: { site: string; name: string }[]
  page: number
  total_pages: number
  can_manage: boolean
  waiting: boolean
}

function locationFor(params: URLSearchParams, path: string) {
  const business_id = params.get('business_id')
  const topic_id = params.get('topic_id')

  return business_id && topic_id ? scopePath(path, { business_id, topic_id }) : path
}

export function SiteHistory({ ctx }: { ctx: PluginContext }) {
  const [params, setParams] = useSearchParams()
  const [data, setData] = useState<History>()
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const pending = useRef(false)
  const selected = params.get('status') || 'all'
  const status = Object.hasOwn(captions, selected) ? selected : 'all'
  const site = params.get('platform') || ''
  const query = new URLSearchParams({ page: params.get('page') || '1', site, status })
  const path = locationFor(params, '/content/distribution?' + query)
  useEffect(() => {
    let live = true
    let tick: ReturnType<typeof setTimeout>
    let loading = false

    async function read() {
      if (!live || pending.current || loading || document.hidden || saving || error) {
        return
      }

      loading = true
      clearTimeout(tick)

      try {
        const result = await ctx.rest<History>(path)

        if (!live || pending.current) {
          return
        }

        setData(result)

        if (result.waiting) {
          tick = setTimeout(() => void read(), 5000)
        }
      } catch {
        if (live) {
          setError('无法读取分发记录，请刷新并确认已连接配套后台。')
        }
      } finally {
        loading = false
      }
    }

    void read()
    document.addEventListener('visibilitychange', read)

    return () => {
      live = false
      document.removeEventListener('visibilitychange', read)
      clearTimeout(tick)
    }
  }, [ctx, path, refresh, saving, error])

  function select(key: string, value: string) {
    setParams(previous => {
      const next = new URLSearchParams(previous)
      next.delete('page')

      if (value && value !== 'all') {
        next.set(key, value)
      } else {
        next.delete(key)
      }

      return next
    })
  }

  async function submit(row: Release, action: string) {
    if (pending.current || !data?.can_manage || error) {
      return
    }

    pending.current = true
    setSaving(true)

    try {
      await ctx.rest(locationFor(params, '/content/' + encodeURIComponent(row.content_id) + '/distribution'), {
        method: 'POST',
        body: { action, release: row.id, revision: row.revision }
      })
      setRefresh(n => n + 1)
    } catch {
      setError('操作结果未确认，刷新记录后再核对。')
    } finally {
      pending.current = false
      setSaving(false)
    }
  }

  return (
    <section aria-label="跨平台分发进度" className="min-w-0 space-y-4 px-5 py-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-2">
          平台
          <select disabled={saving} onChange={event => select('platform', event.target.value)} value={site}>
            <option value="">全部平台</option>
            {data?.sites.map(o => (
              <option key={o.site} value={o.site}>
                {o.name}
              </option>
            ))}
          </select>
        </label>
        <Button
          disabled={saving}
          onClick={() => {
            setError('')
            setRefresh(n => n + 1)
          }}
          size="sm"
          variant="outline"
        >
          刷新记录
        </Button>
      </div>
      {data && (
        <nav aria-label="分发状态" className="flex flex-wrap gap-1">
          {Object.entries(captions).map(([key, label]) => (
            <Button
              aria-pressed={status === key}
              disabled={saving}
              key={key}
              onClick={() => select('status', key)}
              size="sm"
              variant={status === key ? 'secondary' : 'ghost'}
            >
              {label} · {data.counts[key]}
            </Button>
          ))}
        </nav>
      )}
      {error && (
        <p className="text-destructive" role="alert">
          {error}
        </p>
      )}
      {!data && !error && <p role="status">正在读取分发记录…</p>}
      {data && (
        <>
          {!data.can_manage && <p className="text-muted-foreground">当前业务已停止，只能查看历史。</p>}
          {!data.items.length && <p role="status">暂无符合条件的记录。可从「待审核」的稿件中选择「跨平台分发」。</p>}
          <Releases
            busy={saving || !!error}
            items={data.items}
            readOnly={!data.can_manage}
            submit={(item, action) => void submit(item, action)}
          />
          <SourcePagination
            label="分发记录分页"
            onPageChange={page => select('page', String(page))}
            page={data.page}
            totalPages={data.total_pages}
          />
        </>
      )}
    </section>
  )
}
