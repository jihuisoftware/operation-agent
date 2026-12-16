import { Button, Dialog, DialogContent, DialogHeader, DialogTitle, type PluginContext, PreviewImage } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import type { JSONContent } from '@tiptap/core'

import { AssetImage } from './asset-image'
import { versionRequest } from './content-version-actions'
import type { RecordRow } from './types'
import { useCoverPreview } from './use-cover-preview'
import { readImage } from './writing/media'
import { projection } from './writing/projection'

interface Props {
  ctx: PluginContext
  id: string
  close: () => void
  saved: () => Promise<unknown>
  design: () => void
}

interface Manuscript extends RecordRow {
  asset_ids: string[]
  editor_document?: JSONContent
  release?: { state: string; revision: number }
}

export function QuickCover({ ctx, id, close, saved, design }: Props) {
  const [row, setRow] = useState<Manuscript>()
  const [file, setFile] = useState<File>()
  const ai = useCoverPreview(ctx, id)
  const [preview, setPreview] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let live = true
    ctx.rest<{content: Manuscript}>(`/content/${encodeURIComponent(id)}/details`).then(
      data => { if (live) setRow(data.content) }, reason => { if (live) setError(String(reason)) })
    return () => { live = false }
  }, [ctx, id])
  useEffect(() => {
    const url = file ? URL.createObjectURL(file) : ''
    setPreview(url)
    return () => { if (url) URL.revokeObjectURL(url) }
  }, [file])

  const apply = async () => {
    if (!row || busy || ai.pending) return
    setBusy(true)
    setError('')
    try {
      if (file) await applyUpload(ctx, row, file, id)
      else await ai.apply()
      await saved()
      close()
    } catch (reason) { setError(String(reason)) }
    finally { setBusy(false) }
  }
  const scheduled = ['scheduled','waiting_slot'].includes(row?.release?.state || '')
  return <Dialog open onOpenChange={open => { if (!open && !busy) close() }}>
    <DialogContent className="max-w-sm">
      <DialogHeader><DialogTitle>换封面</DialogTitle></DialogHeader>
      <CoverThumbnail ctx={ctx} fileUrl={preview} asset={ai.candidate?.asset_id ?? row?.asset_ids[0]} />
      <Button disabled={busy || ai.pending || !row} variant="outline" onClick={async () => {
        setError('')
        if (row && await ai.generate(row)) setFile(undefined)
      }}>{ai.pending ? '正在生成…' : ai.candidate ? '换一换' : 'AI 生成封面'}</Button>
      <input key={ai.candidate?.id} aria-label="选择封面图片" type="file" accept="image/png,image/jpeg,image/webp" disabled={busy || ai.pending}
        onChange={e => { setError(''); setFile(e.target.files?.[0]) }} />
      <p className="text-xs text-muted-foreground">{file && '应用即确认拥有图片使用权。'}{scheduled && '更换后将取消原排期。'}</p>
      {(error || ai.error) && <p role="alert">{error || ai.error}</p>}
      <div className="flex items-center justify-between">
        <Button variant="ghost" disabled={busy} onClick={design}>设计封面</Button>
        <Button disabled={busy || ai.pending || !row || (!file && !ai.candidate)} onClick={() => void apply()}>{busy ? '正在保存…' : scheduled ? '更换并重新审核' : '应用封面'}</Button>
      </div>
    </DialogContent>
  </Dialog>
}

async function applyUpload(ctx: PluginContext, row: Manuscript, file: File, id: string) {
  const data = await readImage(file)
  const asset = await ctx.rest<{id:string}>('/assets', {method:'POST', body:{name:file.name, data, authorized:true}})
  const embedded = row.editor_document ? projection(row.editor_document).asset_ids : []
  const asset_ids = [...new Set([asset.id, ...row.asset_ids.slice(1), ...embedded])]
  await ctx.rest(`/content/${encodeURIComponent(id)}/versions`, {method:'POST',
    body:versionRequest(row, {asset_ids, expected_release_revision:row.release?.revision ?? 0})})
}

function CoverThumbnail({ctx, fileUrl, asset}: {ctx: PluginContext; fileUrl: string; asset?: string}) {
  return <div className="mx-auto flex aspect-[3/4] w-56 max-w-full items-center justify-center overflow-hidden rounded-lg bg-muted/40">
    {fileUrl ? <PreviewImage alt="新封面预览" className="size-full object-contain" src={fileUrl} /> :
      asset ? <AssetImage className="size-full object-contain" ctx={ctx} eager id={asset} key={asset} /> : <span className="text-xs text-muted-foreground">暂无封面</span>}
  </div>
}
