import {
  Button,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  host,
  type PluginContext
} from '@hermes/plugin-sdk'
import { useRef, useState } from 'react'
import { DeleteIcon } from './delete-icon'
import { Problem } from './simple-problem'
import { endpoint, recyclePath } from './recycle-controls'

export const materialNames = {
  source: '来源',
  organized: '整理结果',
  asset: '图片',
  dataset: '数据集',
  batch: '导入批次',
  file: '业务文件'
}
const tips = {
  source: '原文和关联整理结果会一起移入回收站。已发布记录与运营经验保留。',
  organized: '移除选中的整理结果，保留来源原文和系统分类。',
  asset: '将撤回本业务各主题对所选图片的使用授权。不会删除平台原文或工作文件夹中的图片。',
  dataset: '移除数据集及其导入批次。恢复后需重新启用数据集，历史报告保留。',
  batch: '此批次将退出后续分析，历史报告保留。删除全部有效批次将停用数据集。',
  file: '仅从本主题的业务文件列表移除。磁盘原件、已导入的资料和文件夹读取权限保持不变。'
}
export type MaterialKind = keyof typeof materialNames
interface Row {
  id: string
  day?: string
  cleanup_reason?: string
}
interface Preview {
  name: string
  ticket: string
  counts: { references: number; urls: number; materials: number }
}
interface Pending extends Preview {
  ids: string[]
  block: boolean
}
interface Options {
  ctx: PluginContext
  kind: MaterialKind
  rows: Row[]
  refresh: () => void
  disabled?: boolean
}

export function useMaterialRemoval({ ctx, kind, rows, refresh, disabled }: Options) {
  const [selection, select] = useState<string[] | null>(null)
  const [date, chooseDate] = useState('')
  const [pending, setPending] = useState<Pending>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [undo, setUndo] = useState('')
  const lock = useRef(false)
  const ids = rows.filter(r => selection?.includes(r.id)).map(r => r.id)
  const suggested = rows.filter(r => r.cleanup_reason)
  const name = materialNames[kind]
  async function run(action: 'preview' | 'delete' | 'restore', keys: string[], block = false) {
    if (lock.current || disabled) return
    lock.current = true
    setBusy(true)
    setError('')
    try {
      const target = { kind: 'materials', material: kind, ids: keys, block }
      if (action === 'preview') {
        const receipt = await ctx.rest<Preview>(endpoint, { method: 'POST', body: { ...target, action } })
        setPending({ ...receipt, ids: keys, block })
        return
      }
      const body = action === 'restore' ? { action, id: undo } : { ...target, action, ticket: pending?.ticket }
      const result = await ctx.rest<{ id: string }>(endpoint, { method: 'POST', body })
      setUndo(action === 'restore' ? '' : result.id)
      setPending(undefined)
      select(null)
      chooseDate('')
      refresh()
    } catch (reason) {
      setPending(undefined)
      setError(String(reason))
    } finally {
      lock.current = false
      setBusy(false)
    }
  }
  const control = (key: string, title: string, overlay = false) =>
    !disabled &&
    (selection ? (
      <label
        className={overlay ? 'absolute right-2 top-2 rounded bg-background/90 p-2' : 'inline-flex items-center gap-1'}
      >
        <input
          type="checkbox"
          aria-label={'选择' + title}
          checked={ids.includes(key)}
          disabled={busy || (!ids.includes(key) && ids.length >= 100)}
          onChange={e => select(e.target.checked ? [...ids, key] : ids.filter(id => id !== key))}
        />
      </label>
    ) : (
      <DeleteIcon
        label={'删除' + name + '：' + title}
        disabled={busy}
        overlay={overlay}
        onClick={() => void run('preview', [key])}
      />
    ))
  const toolbar = !disabled && (
    <div className="space-y-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        {(selection || rows.length > 1) && (
          <Button
            size="sm"
            variant="ghost"
            disabled={busy}
            onClick={() => {
              select(selection ? null : [])
              chooseDate('')
            }}
          >
            {selection ? '取消多选' : '多选' + name}
          </Button>
        )}
        {selection && (
          <>
            {rows.some(r => r.day) && (
              <label className="flex items-center gap-1">
                截至
                <input aria-label="选择截止日期" type="date" value={date} onChange={e => chooseDate(e.target.value)} />
              </label>
            )}
            <Button
              size="sm"
              variant="outline"
              disabled={busy}
              onClick={() =>
                select(
                  rows
                    .filter(r => !date || (r.day && r.day.slice(0, 10) <= date))
                    .slice(0, 100)
                    .map(r => r.id)
                )
              }
            >
              选中本页{date ? '符合日期的' : ''}资料
            </Button>
            <span>已选 {ids.length} 项</span>
            {ids.length > 0 && (
              <DeleteIcon
                label={'删除所选' + name + '（' + ids.length + '）'}
                disabled={busy}
                onClick={() => void run('preview', ids)}
              />
            )}
          </>
        )}
        {suggested.length > 0 && (
          <Button
            variant="link"
            size="sm"
            disabled={busy}
            onClick={() => select(suggested.slice(0, 100).map(r => r.id))}
          >
            选中建议清理项（{suggested.length}）
          </Button>
        )}
        {undo && (
          <>
            <span role="status">已移入回收站</span>
            <Button variant="link" size="sm" disabled={busy} onClick={() => void run('restore', [])}>
              撤销删除
            </Button>
            <Button variant="ghost" size="sm" onClick={() => host.navigate(recyclePath)}>
              查看回收站
            </Button>
          </>
        )}
      </div>
      {error && <Problem error={error} />}
      {pending && (
        <Dialog
          open
          onOpenChange={open => {
            if (!open && !busy) setPending(undefined)
          }}
        >
          <DialogContent>
            <DialogHeader>
              <DialogTitle>
                删除{name}「{pending.name}」？
              </DialogTitle>
              <DialogDescription>回收站保留 30 天。{tips[kind]}</DialogDescription>
            </DialogHeader>
            {pending.counts.references > 0 && (
              <p className="text-sm">
                有 {pending.counts.references} 篇稿件引用了这些资料。
                {(kind === 'source' || kind === 'organized') && !pending.block
                  ? '已保存引用版本的稿件仍可编辑、审核和发布。'
                  : '未发布的稿件请先核对引用和授权。'}
              </p>
            )}
            {kind === 'source' && pending.counts.urls > 0 && (
              <label className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={pending.block}
                  disabled={busy}
                  onChange={e => void run('preview', pending.ids, e.target.checked)}
                />
                删除并不再采集（本主题的 {pending.counts.urls} 个网页链接）
              </label>
            )}
            <div className="flex justify-end gap-2">
              <Button variant="outline" disabled={busy} onClick={() => setPending(undefined)}>
                取消
              </Button>
              <Button
                variant="destructive"
                disabled={busy}
                onClick={() => void run('delete', pending.ids, pending.block)}
              >
                确认删除
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </div>
  )
  return { toolbar, control, selecting: selection !== null, preview: (id: string) => run('preview', [id]), setUndo }
}

export function ExcludedSources({ ctx, links, refresh }: { ctx: PluginContext; links: string[]; refresh: () => void }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  if (!links.length) return null
  async function unblock(url: string) {
    setBusy(true)
    setError('')
    try {
      await ctx.rest('/sources/unblock', { method: 'POST', body: { url } })
      refresh()
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <details className="text-sm">
      <summary className="cursor-pointer">不再采集的链接（{links.length}）</summary>
      {links.map(url => (
        <div key={url} className="flex items-center justify-between gap-2 py-1">
          <span className="break-all">{url}</span>
          <Button variant="link" size="sm" disabled={busy} onClick={() => void unblock(url)}>
            允许再采集
          </Button>
        </div>
      ))}
      {error && <Problem error={error} />}
    </details>
  )
}
