import {
  Button, Checkbox, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
  Input, type PluginContext, Textarea
} from '@hermes/plugin-sdk'
import { useState } from 'react'

import { AssetImage } from './asset-image'
import { versionRequest } from './content-version-actions'
import type { RecordRow } from './types'
import { openWriter } from './writing/navigation'

const labels = { title: '只改标题', body: '只改配文', asset_ids: '换图', undo: '撤回上次修改' }
type Part = keyof typeof labels
type Mode = '有标题' | '无标题' | '左右对照'

export interface PreviewOptions {
  work_name: string
  title_mode: 'legacy' | 'explicit'
  allow_omission: boolean
  advice: string
  rich: boolean
  undo?: Exclude<Part, 'undo'>
  undo_value?: string | string[]
  choices: { id: string; name: string }[]
  consent: Record<string, string>
}

interface Props {
  ctx: PluginContext
  row: RecordRow
  options: PreviewOptions
  changed: () => Promise<unknown>
}

interface PictureProps {
  ctx: PluginContext
  ids: string[]
  options: PreviewOptions
  locked?: string
  onChange?: (ids: string[]) => void
}

function Pictures({ ctx, ids, options, locked, onChange }: PictureProps) {
  const [index, select] = useState(0)
  const current = Math.min(index, ids.length - 1)
  const id = ids[current]

  function move(delta: number) {
    const ordered = [...ids]
    const next = current + delta
    ordered.splice(current, 1)
    ordered.splice(next, 0, id)
    onChange?.(ordered)
    select(next)
  }

  return <div className="space-y-2">
    <AssetImage alt={`预览图 ${current + 1}`} className="h-56 w-full rounded-lg bg-muted/30 object-contain" ctx={ctx} eager id={id} />
    <div className="flex flex-wrap items-center justify-center gap-2">
      {ids.length > 1 && ids.map((key, i) =>
        <Button aria-label={`查看第 ${i + 1} 张`} aria-pressed={i === current} key={key} onClick={() => select(i)} size="sm"
          variant={i === current ? 'secondary' : 'ghost'}>{i + 1}</Button>)}
      {id === locked && <span className="text-xs text-muted-foreground">创作卡实拍 · 必须保留</span>}
    </div>
    {onChange && <div className="flex flex-wrap items-center justify-center gap-2">
      <Button disabled={current === 0} onClick={() => move(-1)} size="sm" variant="outline">前移</Button>
      <Button disabled={current === ids.length - 1} onClick={() => move(1)} size="sm" variant="outline">后移</Button>
      <Button disabled={id === locked || ids.length === 1} onClick={() => onChange(ids.filter(key => key !== id))} size="sm" variant="ghost">移除这张</Button>
      <select aria-label="添加已授权图片" className="max-w-full rounded border bg-background p-2 text-sm" disabled={ids.length >= 18}
        onChange={e => { onChange([...ids, e.target.value]); select(ids.length) }} value="">
        <option disabled value="">添加已授权图片</option>
        {options.choices.filter(asset => !ids.includes(asset.id)).map(asset =>
          <option key={asset.id} value={asset.id}>{asset.name}</option>)}
      </select>
      <span className="text-xs text-muted-foreground">第 1 张作为封面 · 共 {ids.length} 张</span>
    </div>}
  </div>
}

function Copy({ title, body, mode }: { title: string; body: string; mode: Mode }) {
  return <div className={mode === '左右对照' ? 'grid gap-3 sm:grid-cols-2' : 'space-y-2'}>
    {mode !== '无标题' && <article aria-label="有标题预览" className="min-w-0 space-y-2 break-words rounded-lg bg-muted/30 p-4">
      <p className="text-xs text-muted-foreground">有标题</p>
      <h3 className="font-semibold">{title}</h3>
      <p className="whitespace-pre-wrap text-sm">{body}</p>
    </article>}
    {mode !== '有标题' && <article aria-label="无标题预览" className="min-w-0 space-y-2 break-words rounded-lg bg-muted/30 p-4">
      <p className="text-xs text-muted-foreground">无标题 · 暂未验证平台发布</p>
      <p className="whitespace-pre-wrap text-sm">{body}</p>
    </article>}
  </div>
}

function confirmedImages(ids: string[], options: PreviewOptions, row: RecordRow) {
  const versions = { ...options.consent, ...row.asset_consent as Record<string, string> }

  return Object.fromEntries(ids.filter(id => versions[id]).map(id => [id, versions[id]]))
}

interface PanelProps extends Props {
  close: () => void
}

function useEdit({ ctx, row, options, changed, close }: PanelProps) {
  const [mode, compare] = useState<Mode>(options.allow_omission ? '左右对照' : '有标题')
  const [part, edit] = useState<Part>()
  const [text, change] = useState('')
  const [pictures, setPictures] = useState(row.asset_ids as string[])
  const [confirmed, confirm] = useState(false)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const release = row.release as { revision: number; state: string } | undefined
  const scheduled = Boolean(release && release.state !== 'cancelled')
  const field = part === 'undo' ? options.undo : part
  const value = part === 'undo' ? options.undo_value : part === 'asset_ids' ? pictures : text
  const ids = (field === 'asset_ids' ? value : row.asset_ids) as string[]
  const title = (field === 'title' ? value : row.title) as string
  const body = (field === 'body' ? value : row.body) as string
  const modified = field && JSON.stringify(row[field]) !== JSON.stringify(value)
  const valid = Boolean(modified && title.trim() && body.trim() && (!scheduled || confirmed))

  function start(next?: Part) {
    edit(next)
    setError('')
    confirm(false)

    if (next) { compare('有标题') }
    change(next === 'body' || next === 'title' ? String(row[next]) : '')
    setPictures(row.asset_ids as string[])
  }

  async function save() {
    if (!valid || !part || saving) { return }
    setSaving(true)
    setError('')

    try {
      const preview_edit = {
        part, confirmed_assets: confirmedImages(ids, options, row),
        ...(part === 'undo' ? {} : { value })
      }

      await ctx.rest(`/content/${encodeURIComponent(row.id)}/versions`, {
        method: 'POST',
        body: versionRequest(row, { preview_edit, expected_release_revision: release?.revision ?? 0,
          cancel_original_schedule: confirmed })
      })
      await changed()
      close()
    } catch (reason) {
      setError(String(reason))
    } finally {
      setSaving(false)
    }
  }

  return { mode, compare, part, text, change, setPictures, confirmed, confirm, error, saving, scheduled,
    ids, title, body, valid, start, save }
}

function Panel(props: PanelProps) {
  const { ctx, row, options, close } = props

  const { mode, compare, part, text, change, setPictures, confirmed, confirm, error, saving, scheduled,
    ids, title, body, valid, start, save } = useEdit(props)

  const locked = (row.selected_topic as { creative_brief?: { asset_id: string } })?.creative_brief?.asset_id
  const modes: Mode[] = options.allow_omission ? ['左右对照', '有标题', '无标题'] : ['有标题']

  return <Dialog onOpenChange={open => { if (!open && !saving) { close() } }} open>
    <DialogContent bodyClassName="flex max-h-[88vh] flex-col" className="w-[94vw] max-w-3xl">
      <DialogHeader>
        <DialogTitle>{part ? labels[part] : '标题对照预览'}</DialogTitle>
        <DialogDescription>内部作品名 · {options.work_name}。预览只在本机显示，切换不会改稿或发布。</DialogDescription>
      </DialogHeader>
      <div className="min-h-0 space-y-4 overflow-y-auto">
        {!part && <div aria-label="预览方式" className="flex flex-wrap justify-center gap-1" role="group">
          {modes.map(item => <Button aria-pressed={item === mode} key={item} onClick={() => compare(item)}
            size="sm" variant={item === mode ? 'secondary' : 'ghost'}>{item}</Button>)}
        </div>}
        <Pictures ctx={ctx} ids={ids} locked={locked} onChange={part === 'asset_ids' && !saving ? setPictures : undefined} options={options} />
        {part === 'title' && <label className="block text-sm">公开标题
          <Input disabled={saving} maxLength={20} onChange={e => change(e.target.value)} value={text} />
        </label>}
        {part === 'body' && <label className="block text-sm">配文
          <Textarea disabled={saving} maxLength={900} onChange={e => change(e.target.value)} rows={5} value={text} />
        </label>}
        <Copy body={body} mode={mode} title={title} />
        {!part && <p className="text-xs text-muted-foreground">{options.advice} 无标题版仅供预览，保存修改需保留公开标题。</p>}
        {part && <p className="text-xs text-muted-foreground">保存后须重新审核。不会自动重做图片，请核对图中文字。</p>}
        {part && scheduled && <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={confirmed} disabled={saving} onCheckedChange={value => confirm(value === true)} />
          确认保存后取消原审核与排期
        </label>}
        {error && <p role="alert">{error}</p>}
      </div>
      <DialogFooter>
        {part ? <>
          <Button disabled={saving} onClick={() => start()} variant="ghost">取消修改</Button>
          <Button disabled={!valid || saving} onClick={() => void save()}>{saving ? '保存中…' : '保存修改'}</Button>
        </> : <>
          <Button onClick={() => start('title')} variant="outline">只改标题</Button>
          {options.rich ? <Button onClick={() => { close(); openWriter(row.id) }} variant="outline">编辑富文本和图片</Button> : <>
            <Button onClick={() => start('body')} variant="outline">只改配文</Button>
            <Button onClick={() => start('asset_ids')} variant="outline">换图</Button>
          </>}
          {options.undo && <Button onClick={() => start('undo')} variant="outline">撤回上次修改</Button>}
          <Button onClick={close}>结束预览</Button>
        </>}
      </DialogFooter>
    </DialogContent>
  </Dialog>
}

export function CreativePreview(props: Props) {
  const [open, setOpen] = useState(false)

  return <>
    <Button onClick={() => setOpen(true)} size="sm" variant="outline">标题对照预览</Button>
    {open && <Panel {...props} close={() => setOpen(false)} />}
  </>
}
