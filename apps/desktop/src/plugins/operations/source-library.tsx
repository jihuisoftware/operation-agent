import { Badge, Button, Codicon, Input, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { CollectionSummary, type CollectionSummaryData } from './collection-summary'
import { ExcludedSources, useMaterialRemoval } from './material-removal'
import { type ArticleSummary, PhoneArticleLinks } from './phone-article-links'
import { type Source, SourceDetail } from './source-detail'
import { ReferencePreview } from './source-image-preview'
import { SourcePagination } from './source-pagination'
import { type SelectionOffer, useTrainingSelection } from './source-training'
import { WorkspaceReferences } from './workspace-references'

interface Catalog {
  training?: SelectionOffer
  phone_articles?: ArticleSummary
  blocked?: string[]
  latest_collection?: CollectionSummaryData | null
  version: number
  topic: string
  total: number
  selected_count: number
  items: Source[]
  page: number
  total_pages: number
}

export function SourceLibrary({
  ctx,
  initialQuery = '',
  initialSelected = null
}: {
  ctx: PluginContext
  initialQuery?: string
  initialSelected?: string | null
}) {
  const [data, setData] = useState<Catalog | null>(null)
  const [search, setSearch] = useState(initialQuery)
  const [query, setQuery] = useState(initialQuery)
  const [page, setPage] = useState(1)
  const [revision, setRevision] = useState(0)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const [selected, setSelected] = useState<string | null>(initialSelected)
  const trial = useTrainingSelection(data?.training)
  const picking = trial.enabled

  const reload = () => {
    setSelected(null)
    setRevision(n => n + 1)
  }

  const removal = useMaterialRemoval({
    ctx,
    kind: 'source',
    rows: data?.items ?? [],
    refresh: reload,
    disabled: pending
  })

  useEffect(() => {
    let disposed = false
    let busy = false

    const refresh = async () => {
      if (busy) {
        return
      }

      busy = true

      try {
        const result = await ctx.rest<Catalog>(`/sources?q=${encodeURIComponent(query)}&page=${page}${picking ? '&training=true' : ''}`)

        if (!disposed) {
          setPage(result.page)
          setData(result)
          setError('')
        }
      } catch (reason) {
        if (!disposed) {
          setError(String(reason))
        }
      } finally {
        busy = false
      }
    }

    setData(null)
    void refresh()

    const timer = setInterval(() => {
      if (!document.hidden) {
        void refresh()
      }
    }, 5000)

    return () => {
      disposed = true
      clearInterval(timer)
    }
  }, [ctx, query, page, revision, picking])

  const reuse = async (source: Source) => {
    if (!data) {
      return
    }

    setPending(true)

    try {
      await ctx.rest(`/sources/${encodeURIComponent(source.id)}/reuse`, {
        method: 'POST',
        body: { version: data.version, enabled: !source.selected }
      })
      setRevision(value => value + 1)
    } catch (reason) {
      setError(String(reason))
    } finally {
      setPending(false)
    }
  }

  return (
    <section aria-label="来源素材库" className="space-y-5">
      <WorkspaceReferences ctx={ctx} />
      {data?.phone_articles && <PhoneArticleLinks ctx={ctx} info={data.phone_articles}
        key={[data.phone_articles.topic, data.phone_articles.account, data.phone_articles.epoch].join(':')}
        refresh={reload} select={setSelected} />}
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <Codicon name="library" />
          来源素材库
        </h2>
        <div className="flex gap-2">
          <Button aria-pressed={picking} onClick={trial.toggle} variant="outline">
            {picking ? '退出选材' : '选择试写资料'}
          </Button>
          <Button onClick={() => setRevision(value => value + 1)} variant="ghost">
            刷新素材
          </Button>
        </div>
      </header>
      <p className="text-sm text-muted-foreground">
        采集资料自动保存图文。当天同主题资料经整理归类后用于选题；历史资料可设为当前主题的长期素材，跨天复用。参考图片不等于已获发布授权。
      </p>
      <form
        className="flex gap-2"
        onSubmit={event => {
          event.preventDefault()
          setQuery(search.trim())
          setPage(1)
        }}
      >
        <Input
          aria-label="搜索来源素材"
          maxLength={200}
          onChange={event => setSearch(event.target.value)}
          placeholder="按标题、正文或来源搜索"
          type="search"
          value={search}
        />
        <Button type="submit" variant="outline">
          搜索
        </Button>
      </form>
      {picking && data && (data.training ? trial.toolbar : <p role="alert">当前业务未启用或后台暂不支持从素材库试写。</p>)}
      {removal.toolbar}
      <ExcludedSources ctx={ctx} links={data?.blocked ?? []} refresh={reload} />
      {error && (
        <p className="text-destructive" role="alert">
          {error}
        </p>
      )}
      {data ? (
        <>
          {data.latest_collection && <CollectionSummary ctx={ctx} data={data.latest_collection} />}
          <p className="text-xs text-muted-foreground">
            {data.topic || '尚未设置主题'} · 共 {data.total} 条资料 · 长期复用 {data.selected_count} 条
          </p>
          {!data.items.length && <p>暂无匹配的来源；信息采集完成后会自动显示。</p>}
          <div className="grid grid-cols-[repeat(auto-fill,minmax(240px,1fr))] gap-4">
            {data.items.map(source => (
              <article className="flex min-w-0 flex-col gap-3 rounded-xl bg-muted/20 p-4" key={source.id}>
                <ReferencePreview ctx={ctx} image={source.images?.find(image => image.id)} />
                <h3 className="line-clamp-2 min-h-[2lh] font-medium">{source.title}</h3>
                {trial.control(source)}
                <p className="line-clamp-2 break-words text-sm text-muted-foreground">
                  {source.excerpt || source.summary || source.error || '暂无正文'}
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge variant="muted">{source.scope_topic?.trim() || '历史资料'}</Badge>
                  {source.author?.trim() && (
                    <span className="truncate text-xs text-muted-foreground">{source.author.trim()}</span>
                  )}
                  {source.cleanup_reason && <Badge variant="muted">建议清理 · {source.cleanup_reason}</Badge>}
                  {source.selected && <Badge>已选复用</Badge>}
                  {source.state !== 'read' && <Badge variant="muted">未取得正文</Badge>}
                </div>
                <div className="mt-auto flex flex-wrap gap-2">
                  <Button onClick={() => setSelected(source.id)} variant="outline">
                    查看图文
                  </Button>
                  <Button
                    disabled={pending || !data.topic || source.state !== 'read'}
                    onClick={() => void reuse(source)}
                    variant={source.selected ? 'secondary' : 'ghost'}
                  >
                    {source.selected ? '取消长期复用' : '加入长期素材'}
                  </Button>
                  <div className="ml-auto">{removal.control(source.id, source.title || '未命名来源')}</div>
                </div>
              </article>
            ))}
          </div>
          <SourcePagination
            key={`${query}:${data.page}:${data.total_pages}`}
            onPageChange={setPage}
            page={data.page}
            totalPages={data.total_pages}
          />
        </>
      ) : (
        !error && <p>正在读取来源素材…</p>
      )}
      {selected && <SourceDetail ctx={ctx} identity={selected} key={selected} onClose={() => setSelected(null)} />}
    </section>
  )
}
