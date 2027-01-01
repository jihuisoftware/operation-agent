import { Button, ConfirmDialog, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { AssetImage } from '../asset-image'

import type { Writer } from './controller'
import { readImage } from './media'
import { base } from './types'

const labels = {
  confirmed: '已授权',
  unconfirmed: '需要重新授权',
  revoked: '已撤回，请移除或更换图片',
  missing: '未找到原图，请更换图片',
  unavailable: '暂不可授权',
  changed: '授权有变化，请刷新'
}

interface Item {
  id: string
  state: keyof typeof labels
  name?: string
  proof?: string
}

export interface ImageReview {
  revision: number
  items: Item[]
}

interface Props {
  choiceError?: string
  controller: Writer
  ctx: PluginContext
  ids: string[]
  legacy: boolean
  refresh: () => void
  review?: ImageReview
}

interface ConfirmProps extends Pick<Props, 'controller' | 'ctx' | 'refresh'> {
  index: number
  item: Item
  revision: number
}

async function matchingFile(file: File, id: string) {
  const data = await readImage(file)
  const binary = atob(data)
  const bytes = new Uint8Array(binary.length)

  for (let i = 0; i < bytes.length; i++) {
    bytes[i] = binary.charCodeAt(i)
  }

  const digest = await crypto.subtle.digest('SHA-256', bytes)
  const key = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('')

  if (key !== id) {
    throw new Error('所选文件与草稿原图不一致，请选择未经修改的原文件。')
  }

  return data
}

function ImageConfirmation({ controller, ctx, index, item, refresh, revision }: ConfirmProps) {
  const input = useRef<HTMLInputElement>(null)
  const attempt = useRef(0)
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState('')
  const [original, setOriginal] = useState<{ name: string; data: string }>()

  useEffect(() => () => { attempt.current++ }, [ctx, controller])

  async function select(file: File) {
    const active = ++attempt.current
    setError('')
    setChecking(true)

    try {
      const data = await matchingFile(file, item.id)

      if (active === attempt.current) { setOriginal({ name: file.name, data }) }
    } catch (reason) {
      if (active === attempt.current) { setError(String(reason)) }
    } finally {
      if (active === attempt.current) { setChecking(false) }
    }
  }

  async function confirm() {
    const { draft, dirty, conflict, pending } = controller.state.get()

    if (!original || dirty || conflict || pending || draft.revision !== revision) {
      throw new Error('草稿已变化，请刷新图片状态。')
    }

    const active = attempt.current

    const result = await ctx.rest<{ id: string }>(base + '/' + encodeURIComponent(draft.id) + '/confirm-image', {
      method: 'POST',
      body: { ...original, asset_id: item.id, authorized: true, expected_revision: revision, proof: item.proof }
    })

    if (result.id !== item.id) { throw new Error('授权结果无法核对，请刷新图片状态。') }

    if (active === attempt.current) { refresh() }
  }

  return (
    <div className="space-y-1 text-sm">
      <p className="break-all text-muted-foreground">{item.name} · 请选择未经修改的原文件</p>
      <input
        accept="image/png,image/jpeg,image/webp"
        aria-label={`选择第 ${index + 1} 张原图`}
        hidden
        onChange={event => {
          const file = event.target.files?.[0]
          event.target.value = ''

          if (file) { void select(file) }
        }}
        ref={input}
        type="file"
      />
      <Button disabled={checking} onClick={() => input.current?.click()} size="sm" variant="outline">
        {checking ? '正在核对原图' : '选择原图并核对'}
      </Button>
      {error && <p role="alert">{error}</p>}
      {original && (
        <ConfirmDialog
          confirmLabel="确认授权这张图"
          description={`「${original.name}」与草稿原图一致。确认后将上传原文件，授权当前业务的所有主题使用此图。稿件仍需另行审核。`}
          onClose={() => setOriginal(undefined)}
          onConfirm={confirm}
          open
          title={`确认有权使用第 ${index + 1} 张图片？`}
        />
      )}
    </div>
  )
}

function reviewedImages(review: ImageReview | undefined, revision: number, ids: string[]) {
  if (review?.revision !== revision || ids.length !== review.items.length) { return }

  if (ids.every((id, index) => id === review.items[index].id)) { return review.items }
}

export function ImageReviewPanel({ choiceError, controller, ctx, ids, legacy, refresh, review }: Props) {
  const { draft, conflict, dirty, pending: saving } = useValue(controller.state)
  const editing = dirty || conflict || Boolean(saving)
  const current = editing ? undefined : reviewedImages(review, draft.revision, ids)
  const pending = current?.filter(item => item.state !== 'confirmed').length ?? 0

  return (
    <details>
      <summary>正文图片与封面选择{pending > 0 && ` · ${pending} 张待核对`}</summary>
      {ids.length > 0 && draft.revision > 0 && !legacy && (
        <Button disabled={editing} onClick={refresh} size="sm" variant="ghost">刷新图片状态</Button>
      )}
      {ids.length > 0 && choiceError && <p role="alert">图片状态未能核对，请刷新后再试。</p>}
      {ids.length > 0 && draft.revision > 0 && legacy && (
        <p className="text-sm text-muted-foreground">当前后台不支持逐张核对。请到资料页重新上传获授权的原图。</p>
      )}
      {ids.length > 0 && review && !current && (
        <p className="text-sm text-muted-foreground">请在草稿保存后刷新图片状态。</p>
      )}
      {ids.map((id, index) => {
        const item = current?.[index]

        return (
          <div className="my-3 space-y-2" key={id}>
            {item && <p className="text-sm">第 {index + 1} 张 · {labels[item.state]}</p>}
            <AssetImage ctx={ctx} id={id} key={item?.state} />
            {item?.state === 'unconfirmed' && item.proof && (
              <ImageConfirmation
                controller={controller}
                ctx={ctx}
                index={index}
                item={item}
                key={item.proof}
                refresh={refresh}
                revision={draft.revision}
              />
            )}
            <Button
              aria-pressed={draft.cover_asset_id === id}
              onClick={() => controller.edit({ cover_asset_id: id })}
              size="sm"
              variant="outline"
            >
              设为封面
            </Button>
          </div>
        )
      })}
      {draft.cover_asset_id && (
        <Button onClick={() => controller.edit({ cover_asset_id: '' })} variant="ghost">
          取消独立封面
        </Button>
      )}
    </details>
  )
}
