import { CopyButton, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, formatTimestamp, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { SourceImageGallery } from './source-image-gallery'
import type { ReferenceImage } from './source-image-preview'

interface WebObservations {
  windows: number
  searches: number
  reads: number
  recent: { operation: 'search' | 'read'; window: number; received_at: string }[]
}

export interface Source {
  phone_links?: { shares: number; devices: number; latest: string }
  web_observations?: WebObservations
  cleanup_reason?:string
  day?:string
  document_language?: string
  origins?: { type: string; version?: number; query?: string; language?: string; feed?: string; keyword?: string; seen?: string }[]
  id: string
  title: string
  url: string
  excerpt?: string
  text?: string
  summary?: string
  author?: string
  collected_at?: string
  published_at?: string
  scope_topic?: string
  attempts?: number
  truncated?: boolean
  original_chars?: number
  state: string
  error?: string
  images?: ReferenceImage[]
  selected: boolean
  content_versions?: { id: string; title: string; day: string }[]
}

const languages: Record<string, string> = { en: '英文', zh: '中文' }

function describeOrigin(origin: NonNullable<Source['origins']>[number]) {
  let label: string

  switch (origin.type) {
    case 'search': {
      const terms = [origin.keyword?.trim(), origin.query?.trim()].filter(Boolean).join(' → ')
      label = [`${languages[origin.language || ''] || ''}检索`, terms].filter(Boolean).join(' · ')

      break
    }

    case 'rss':
      label = ['订阅', origin.feed?.trim()].filter(Boolean).join('：')

      break

    case 'kanban':
      label = '看板采集'

      break

    case 'manual_article':
      return Number.isSafeInteger(origin.version) ? `手动确认的公开正文 · 规则版本 ${origin.version}` : '手动确认的公开正文'

    case 'configured':
      label = '指定网址'

      break

    default:
      return ''
  }

  return [label, origin.seen?.trim()].filter(Boolean).join(' · ')
}

function WebHistory({ history }: { history: WebObservations }) {
  const counts = [
    `${history.windows} 个网页窗口`,
    history.searches ? `搜索发现 ${history.searches} 次` : '',
    history.reads ? `读取正文 ${history.reads} 次` : ''
  ]

  return (
    <details className="text-xs text-muted-foreground">
      <summary className="cursor-pointer focus-visible:outline-auto">{counts.filter(Boolean).join(' · ')}</summary>
      <p className="mt-2">窗口按首次记录这条资料的顺序编号。搜索发现仅表示结果页列出了这条资料。</p>
      <ol aria-label="最近采集记录" className="mt-1 space-y-1">
        {history.recent.map((entry, index) => (
          <li key={index}>
            窗口 {entry.window} · {entry.operation === 'search' ? '搜索发现' : '读取正文'} · {formatTimestamp(entry.received_at)}
          </li>
        ))}
      </ol>
      {history.searches + history.reads > history.recent.length && <p>仅列出最近 {history.recent.length} 条记录</p>}
    </details>
  )
}

function SourceMetadata({ source }: { source: Source }) {
  const author = source.author?.trim()
  const published = source.published_at?.trim()
  const collected = source.collected_at?.trim()

  const byline = [
    author && `作者：${author}`,
    published && `发布时间：${published}`,
    collected && `采集时间：${formatTimestamp(collected)}`
  ].filter(Boolean).join(' · ')

  const language = languages[source.document_language || '']
  const origins = source.origins?.map(describeOrigin).filter(Boolean) || []

  return <>
    {byline && <p className="text-xs text-muted-foreground">{byline}</p>}
    {(language || origins.length > 0) && <div className="text-xs text-muted-foreground">
      {language && <p>正文语言：{language}</p>}
      {origins.map((origin, index) => <p key={index}>{origin}</p>)}
    </div>}
  </>
}

interface SourceResponse {
  ctx: PluginContext
  identity: string
  source?: Source
  error?: string
}

export function SourceDetail({
  ctx,
  identity,
  onClose
}: {
  ctx: PluginContext
  identity: string
  onClose: () => void
}) {
  const [response, setResponse] = useState<SourceResponse | null>(null)
  // The same note can have the same ID in two topics with different access.
  const { source, error } = response?.ctx === ctx && response.identity === identity ? response : {}

  useEffect(() => {
    let disposed = false
    void ctx
      .rest<Source>(`/sources/${encodeURIComponent(identity)}`)
      .then(value => {
        if (!disposed) {
          setResponse({ ctx, identity, source: value })
        }
      })
      .catch(reason => {
        if (!disposed) {
          setResponse({ ctx, identity, error: String(reason) })
        }
      })

    return () => {
      disposed = true
    }
  }, [ctx, identity])

  const images = source?.images?.filter(image => image.id) || []

  return (
    <Dialog
      onOpenChange={open => {
        if (!open) {
          onClose()
        }
      }}
      open
    >
      <DialogContent bodyClassName="gap-4" className="sm:max-w-4xl">
        <DialogHeader>
          <DialogTitle>{source?.title || '读取图文详情'}</DialogTitle>
          <DialogDescription>原始来源、参考图片和内容引用记录</DialogDescription>
        </DialogHeader>
        {error && <p role="alert">{error}</p>}
        {source && (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <span className="break-all text-xs text-muted-foreground">{source.url}</span>
              <CopyButton label="复制来源链接" text={source.url}>
                复制来源链接
              </CopyButton>
            </div>
            <SourceMetadata source={source} />
            {source.web_observations && <WebHistory history={source.web_observations} />}
            {source.phone_links && <p className="text-xs text-muted-foreground">
              手机分享同一网址 {source.phone_links.shares} 次 · {source.phone_links.devices} 个设备标识 · 最近 {formatTimestamp(source.phone_links.latest)}。仅核对网址，手机正文未读取。
            </p>}
            {source.truncated && (
              <p className="text-sm text-muted-foreground">
                正文已截取，原提取结果约 {source.original_chars} 字符；分析仅依据当前保存的片段。
              </p>
            )}
            {source.attempts && (
              <p className="text-xs text-muted-foreground">该来源当日读取尝试：{source.attempts} 次</p>
            )}
            {images.length ? (
              <SourceImageGallery ctx={ctx} images={images} key={source.id || identity} />
            ) : (
              <p className="text-xs text-muted-foreground">此来源没有采集到图片，已保留正文。</p>
            )}
            {source.summary && <p className="rounded-lg bg-muted/30 p-3">{source.summary}</p>}
            <div className="whitespace-pre-wrap break-words select-text">
              {source.text || source.error || '未取得正文'}
            </div>
            <CopyButton label="复制来源图文记录" text={() => JSON.stringify(source, null, 2)}>
              复制完整图文记录
            </CopyButton>
            <details>
              <summary className="cursor-pointer">
                已引用此来源的内容版本（{source.content_versions?.length || 0}）
              </summary>
              {source.content_versions?.map(item => (
                <p className="text-sm" key={item.id}>
                  {item.title} · {item.day}
                </p>
              ))}
            </details>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
