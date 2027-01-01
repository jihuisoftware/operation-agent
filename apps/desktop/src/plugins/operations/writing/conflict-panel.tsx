import { Button, ConfirmDialog, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useMemo, useState } from 'react'

import { AssetImage } from '../asset-image'

import { canonical, type ConflictReview } from './conflict'
import type { Writer } from './controller'
import { projection } from './projection'
import { type Draft, hasDraftContent } from './types'

interface Props {
  act: (fn: () => Promise<unknown>) => Promise<void>
  busy: boolean
  controller: Writer
  ctx: PluginContext
  resolved: (id?: string) => void
}

// Compare the changed span in linear time even for long, repetitive manuscripts.
function textRange(local: string, remote: string) {
  const a = Array.from(local)
  const b = Array.from(remote)
  let start = 0
  let end = 0

  while (start < a.length && a[start] === b[start]) {start++}

  while (end < Math.min(a.length, b.length) - start && a.at(-end - 1) === b.at(-end - 1)) {end++}

  return { start, end }
}

function highlight(text: string, range: ReturnType<typeof textRange>) {
  const chars = Array.from(text)
  const last = chars.length - range.end

  return (
    <>
      {range.start > 80 && '…'}
      {chars.slice(Math.max(0, range.start - 80), range.start).join('')}
      <mark className="bg-secondary text-foreground">{chars.slice(range.start, last).join('') || '〔此处为空〕'}</mark>
      {chars.slice(last, last + 80).join('')}
      {range.end > 80 && '…'}
    </>
  )
}

function compare(draft: Draft) {
  return { ...projection(draft.document, draft.cover_asset_id), draft }
}

function Versions({ ctx, review }: { ctx: PluginContext; review: ConflictReview }) {
  const [local, remote] = useMemo(() => [compare(review.local), compare(review.remote)], [review])
  const changed = local.body !== remote.body
  const range = useMemo(() => textRange(local.body, remote.body), [local, remote])
  const formatting = !changed && canonical(local.draft.document) !== canonical(remote.draft.document)

  return (
    <>
      {formatting && <p>两版纯文字相同，格式、图片位置或其他文档内容有差异。</p>}
      {changed && <p className="text-xs text-muted-foreground">高亮从首处差异到末处差异，省略号表示折叠的相同文字。</p>}
      <div className="grid max-h-80 gap-4 overflow-auto md:grid-cols-2">
        {[local, remote].map(({ draft, body, asset_ids, pending_images }, index) => (
          <div className="min-w-0 space-y-2 break-words" key={index}>
            <h3 className="font-semibold">{index === 0 ? '本机修改 · 基于修订' : '后台版本 · 修订'} {draft.revision}</h3>
            <p className="whitespace-pre-wrap">{draft.title || '未命名草稿'}</p>
            <p className="whitespace-pre-wrap text-sm">{changed ? highlight(body, range) : body || '暂无正文'}</p>
            <p className="break-all text-xs text-muted-foreground">
              {draft.original ? '已声明原创' : '未声明原创'} · 引用 {draft.source_ids.join('、') || '无'}
            </p>
            {asset_ids.length > 0 && (
              <ol className="flex flex-wrap gap-2">
                {asset_ids.map((id, i) => (
                  <li className="w-16 text-xs" key={id}>
                    <AssetImage className="size-16 object-contain" ctx={ctx} id={id} thumbnail />
                    第 {i + 1} 张{draft.cover_asset_id === id && ' · 封面'}
                  </li>
                ))}
              </ol>
            )}
            {pending_images.length > 0 && <p>待导入图片 {pending_images.length} 张</p>}
          </div>
        ))}
      </div>
    </>
  )
}

export function ConflictPanel({ act, busy, controller, ctx, resolved }: Props) {
  const { draft } = useValue(controller.state)
  const [snapshot, setSnapshot] = useState<ConflictReview>()
  const [discard, setDiscard] = useState(false)
  const review = snapshot?.local === draft ? snapshot : undefined

  return (
    <section aria-label="草稿版本冲突" className="space-y-3 bg-muted px-4 py-3 text-sm">
      <p>本机修改尚未同步。保留两版会将本机修改另存为工作稿，后台版本保持原样。</p>
      {review && <Versions ctx={ctx} review={review} />}
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => void act(async () => {
          setDiscard(false)
          setSnapshot(await controller.compare())
        })} size="sm" variant="outline">
          {snapshot ? '重新对照' : '对照两版'}
        </Button>
        {review && (
          <>
            <Button disabled={busy || !hasDraftContent(draft)} onClick={() => void act(async () => {
              const copy = await controller.copy(review)
              resolved(copy.id)
            })} size="sm">保留两版</Button>
            <Button disabled={busy} onClick={() => setDiscard(true)} size="sm" variant="ghost">
              使用后台版本
            </Button>
          </>
        )}
      </div>
      {review && discard && (
        <ConfirmDialog
          confirmLabel="放弃本机修改"
          description={`将载入「${review.remote.title || '未命名草稿'}」的修订 ${review.remote.revision}。未另存的本机修改将丢失。`}
          destructive
          onClose={() => setDiscard(false)}
          onConfirm={() => act(async () => {
            setDiscard(false)
            await controller.reload(review)
            resolved()
          })}
          open
          title="放弃本机修改？"
        />
      )}
    </section>
  )
}
