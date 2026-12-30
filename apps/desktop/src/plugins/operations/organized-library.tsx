import {
  Badge,
  Button,
  Codicon,
  CopyButton,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  formatTimestamp,
  Input,
  type PluginContext
} from '@hermes/plugin-sdk'
import { type ReactNode, useEffect, useRef, useState } from 'react'

import { type PeerStudy, StudyChoice } from './creative-settings'
import { useMaterialRemoval } from './material-removal'
import { type DocumentCoverage, OrganizationCoverage } from './organization-coverage'
import { ReferencePreview } from './source-image-preview'
import { SourcePagination } from './source-pagination'

const PAGE_SIZE = 24

interface Material {
  id: string
  source_id: string
  title: string
  url: string
  category: string
  summary: string
  relevant: boolean
  facts: string[]
  opinions: string[]
  uncertainties: string[]
  keywords: string[]
  created: string
  source_day: string
  peer_study?: PeerStudy
  text_truncated: boolean
  coverage?: DocumentCoverage
  images?: { id?: string; url: string; state: string }[]
}
interface Catalog {
  latest_counts?: {
    added?: number
    reused?: number
    reused_segments?: number
    reused_batches?: number
    awaiting_document?: number
    pending?: number
  }
  topic: string
  total: number
  organized: number
  usable: number
  pending: number
  matching: number
  categories: Record<string, number>
  items: Material[]
  next_cursor: number | null
}

export function OrganizedLibrary({
  ctx,
  initialQuery = '',
  initialCategory = '',
  peers = false
}: {
  ctx: PluginContext
  initialQuery?: string
  initialCategory?: string
  peers?: boolean
}) {
  const heading = peers ? '运营研究' : '资料整理与归类'
  const [data, setData] = useState<Catalog | null>(null)
  const [search, setSearch] = useState(initialQuery)
  const [query, setQuery] = useState(initialQuery)
  const [category, setCategory] = useState(peers ? '运营研究' : initialCategory)
  const [page, setPage] = useState(1)
  const [revision, setRevision] = useState(0)
  const [error, setError] = useState('')
  const cursor = (page - 1) * PAGE_SIZE

  const removal = useMaterialRemoval({
    ctx,
    kind: 'organized',
    rows: (data?.items ?? []).map(r => ({ id: r.id, day: r.source_day })),
    refresh: () => setRevision(n => n + 1)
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
        const next = await ctx.rest<Catalog>(
          `/organized-sources?q=${encodeURIComponent(query)}&category=${encodeURIComponent(category)}&cursor=${cursor}`
        )

        if (!disposed) {
          setPage(current => Math.min(current, Math.max(1, Math.ceil(next.matching / PAGE_SIZE))))
          setData(next)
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
  }, [ctx, query, category, cursor, revision])

  return (
    <section aria-label={heading} className="min-w-0 space-y-4 px-5 py-3 text-sm">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <Codicon name="library" />
          {heading}
        </h2>
        <Button onClick={() => setRevision(value => value + 1)} variant="ghost">
          刷新资料
        </Button>
      </header>
      {removal.toolbar}
      <p className="text-sm text-muted-foreground">
        {peers
          ? '按研究日期展示小红书同类作品。点赞为搜索时的页面读数，仅供比较本批样本。打开详情查看写法和原帖链接。'
          : '当日及已加入长期素材的相关资料用于后续生产。原文陈述未经独立核实。'}
      </p>
      {error && (
        <p className="text-destructive" role="alert">
          {error}
        </p>
      )}
      {!data && !error && <p>正在读取整理资料…</p>}
      {data && (
        <>
          <p className="text-sm text-muted-foreground">当前主题：{data.topic || '未设置'}</p>
          {!peers && <CollectionStats data={data} />}
          <form
            className="flex flex-wrap gap-2"
            onSubmit={event => {
              event.preventDefault()
              setQuery(search.trim())
              setPage(1)
            }}
          >
            <Input
              aria-label={peers ? '搜索运营研究' : '搜索整理资料'}
              maxLength={200}
              onChange={e => setSearch(e.target.value)}
              placeholder={peers ? '搜索标题、写法或原创角度' : '搜索摘要、关键词或原文标题'}
              type="search"
              value={search}
            />
            <Button type="submit" variant="outline">
              搜索
            </Button>
          </form>
          {!peers && (
            <div aria-label="资料分类" className="flex flex-wrap gap-2">
              <Button
                aria-pressed={!category}
                onClick={() => {
                  setCategory('')
                  setPage(1)
                }}
                variant="ghost"
              >
                全部分类
              </Button>
              {Object.entries(data.categories).map(([name, count]) => (
                <Button
                  aria-pressed={category === name}
                  key={name}
                  onClick={() => {
                    setCategory(name)
                    setPage(1)
                  }}
                  variant="ghost"
                >
                  {name} · {count}
                </Button>
              ))}
            </div>
          )}
          {!peers && !!data.pending && (
            <p className="text-sm text-muted-foreground">
              还有 {data.pending} 条待整理。可在定时任务中启用“资料整理与归类”，开发时也可单独调试；已完成的资料会复用。
            </p>
          )}
          {!data.items.length && <p>{peers ? '暂无匹配的作品。可在运营计划的「日常操作」中开启运营研究。' : '暂无符合筛选条件的整理资料。'}</p>}
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {data.items.map(row => (
              <MaterialCard
                ctx={ctx}
                key={row.id}
                remove={removal.control(row.id, row.title || row.summary)}
                row={row}
              />
            ))}
          </div>
          <p className="text-xs text-muted-foreground">共 {data.matching} 条</p>
          <SourcePagination
            key={page}
            label="整理资料分页"
            onPageChange={setPage}
            page={page}
            totalPages={Math.max(1, Math.ceil(data.matching / PAGE_SIZE))}
          />
        </>
      )}
    </section>
  )
}

function CollectionStats({ data }: { data: Catalog }) {
  return (
    <>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          ['可用来源', data.total],
          ['已整理', data.organized],
          ['相关资料', data.usable],
          ['待整理', data.pending]
        ].map(([label, count]) => (
          <div className="rounded-lg bg-muted/30 p-3" key={label}>
            <div className="text-xs text-muted-foreground">{label}</div>
            <strong className="text-xl">{count}</strong>
          </div>
        ))}
      </div>
      <p className="text-sm text-muted-foreground">
        最近一次新整理 {data.latest_counts?.added ?? '未记录'}，整篇复用{' '}
        {data.latest_counts?.reused ?? '未记录'}，待补正文 {data.latest_counts?.awaiting_document ?? '未记录'}，
        待整理 {data.latest_counts?.pending ?? '未记录'}。
        {!!data.latest_counts?.reused_segments && (
          <span>更新长文时复用 {data.latest_counts.reused_batches} 批共 {data.latest_counts.reused_segments} 段，整篇已重新汇总。</span>
        )}
      </p>
    </>
  )
}

function MaterialCard({ ctx, row, remove }: { ctx: PluginContext; row: Material; remove: ReactNode }) {
  const titleRef = useRef<HTMLHeadingElement>(null)
  const title = row.title || '未命名来源'

  const groups: [string, string[]][] = [
    ['事实陈述（未独立核实）', row.facts],
    ['作者观点', row.opinions],
    ['待核实与限制', row.uncertainties]
  ]

  return (
    <article className="row-span-6 grid min-w-0 grid-rows-subgrid gap-y-3 rounded-lg bg-muted/20 p-4">
      {row.peer_study ? (
        <div className="space-y-1">
          <p className="text-xs text-muted-foreground">写法观察 · {row.peer_study.day}</p>
          <p className="line-clamp-3 text-sm">{row.peer_study.technique}</p>
        </div>
      ) : <ReferencePreview ctx={ctx} image={row.images?.find(image => image.id)} />}
      <div className="flex flex-wrap content-start items-start gap-2">
        {row.peer_study && <Badge>小红书 · {row.peer_study.likes ? row.peer_study.likes + ' 赞' : '点赞未显示'}</Badge>}
        <Badge>{row.category}</Badge>
        <Badge>{row.relevant ? '供后续分析' : '不相关 · 不用于生产'}</Badge>
        <div className="ml-auto">{remove}</div>
      </div>
      <h3 className="line-clamp-2 h-[2lh] break-words font-medium">{title}</h3>
      <p className="line-clamp-3 h-[3lh] break-words text-sm">{row.peer_study ? '可尝试 · ' + row.peer_study.angle : row.summary}</p>
      <div className="flex h-9 flex-wrap content-start gap-x-2 gap-y-1 overflow-hidden text-xs leading-4 text-muted-foreground">
        {row.keywords.map(word => (
          <span className="max-w-full truncate" key={word}>
            #{word}
          </span>
        ))}
      </div>
      <Dialog>
        <DialogTrigger asChild>
          <Button className="justify-self-start" variant="outline">
            {row.peer_study ? '查看研究详情与来源' : '查看整理详情与来源'}
          </Button>
        </DialogTrigger>
        <DialogContent
          aria-describedby={undefined}
          className="sm:max-w-2xl"
          onOpenAutoFocus={event => {
            event.preventDefault()
            titleRef.current?.focus()
          }}
        >
          <DialogHeader className="pr-7">
            <DialogTitle className="break-words" ref={titleRef} tabIndex={-1}>
              {title}
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-3 break-words text-sm select-text">
            {row.peer_study && (
              <div className="space-y-2 rounded-lg bg-muted/40 p-3">
                <p className="text-xs text-muted-foreground">运营研究 · {row.peer_study.day} · {row.peer_study.likes ? row.peer_study.likes + ' 赞' : '点赞未显示'}</p>
                <p><strong>写法观察</strong> {row.peer_study.technique}</p>
                <p><strong>原创角度</strong> {row.peer_study.angle}</p>
                <StudyChoice ctx={ctx} source={row.source_id} study={row.peer_study} />
              </div>
            )}
            {row.coverage && <OrganizationCoverage coverage={row.coverage} />}
            {row.summary && (
              <div>
                <h4 className="font-medium">文章摘要</h4>
                <p>{row.summary}</p>
              </div>
            )}
            {groups.map(([name, values]) => (
              <div key={name}>
                <h4 className="font-medium">{name}</h4>
                {values.length ? (
                  <ul className="list-disc pl-5">
                    {values.map((value, index) => (
                      <li key={index}>{value}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-muted-foreground">未提取到内容</p>
                )}
              </div>
            ))}
            {row.text_truncated && <p>正文较长，本次整理覆盖前 6,000 字；其余内容仍在原始资料中。</p>}
            <p className="break-all">原始链接：{row.url}</p>
            <p className="text-xs text-muted-foreground">
              来源日期 {row.source_day} · 整理于 {formatTimestamp(row.created)}
            </p>
            <CopyButton label="复制完整整理记录" text={() => JSON.stringify(row, null, 2)}>
              复制完整整理记录
            </CopyButton>
          </div>
        </DialogContent>
      </Dialog>
    </article>
  )
}
