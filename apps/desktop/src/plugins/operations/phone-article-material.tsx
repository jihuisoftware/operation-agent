import {
  Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, type PluginContext
} from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

interface Material {
  id: string
  source: string
  day: string
  topic: string
  title: string
  excerpt: string
  url: string
  selected: boolean
  review: string
}

interface Props {
  ctx: PluginContext
  account: string
  epoch: number
  id: string
  source: string
  label: string
  close: (refresh: boolean) => void
}

const path = '/workspaces/phone-articles'

function matches(item: Material, id: string, source: string) {
  return item?.id === id && item.source === source && typeof item.selected === 'boolean' &&
    /^[a-f0-9]{64}$/.test(item.review) && [item.title, item.excerpt, item.topic, item.url, item.day]
      .every(value => typeof value === 'string' && value.trim())
}

export function PhoneArticleMaterial({ ctx, account, epoch, id, source, label, close }: Props) {
  const [item, setItem] = useState<Material>()
  const [revision, retry] = useState(0)
  const [saving, setSaving] = useState(false)
  const [attempted, setAttempted] = useState(false)
  const [done, setDone] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let current = true
    const body = { action: 'review_material', account, epoch, id, source }
    setError('')
    void ctx.rest<Material>(path, { method: 'POST', body }).then(result => {
      if (!current) { return }

      if (matches(result, id, source)) { setItem(result) }
      else { setError('资料与手机线索不匹配，请刷新线索。') }
    }).catch(reason => { if (current) { setError(String(reason)) } })

    return () => { current = false }
  }, [account, ctx, epoch, id, revision, source])

  async function confirm(material: Material) {
    if (saving || done || material !== item) {return}
    setSaving(true)
    setAttempted(true)

    try {
      const action = material.selected ? 'unpin_material' : 'pin_material'
      const body = { action, account, epoch, id, source, review: material.review }
      const result = await ctx.rest<Material>(path, { method: 'POST', body })

      if (!matches(result, id, source) || result.selected === material.selected || result.review === material.review) {
        throw new Error('复用状态未确认')
      }

      setItem(result)
      setDone(true)
    } catch {
      setItem(undefined)
      setError('本次变更未确认，请先核对当前复用状态。不会自动再次提交。')
    } finally {
      setSaving(false)
    }
  }

  return <Dialog onOpenChange={open => { if (!open && !saving) { close(attempted) } }} open>
    <DialogContent className="max-w-lg">
      <DialogHeader>
        <DialogTitle>核对网页资料的长期复用</DialogTitle>
        <DialogDescription>{label}。仅使用电脑中已确认保存的网页原文，不读取手机正文。</DialogDescription>
      </DialogHeader>
      {error && <p role="alert">{error}</p>}
      {!item && !error && <p role="status">正在核对线索和已保存的资料…</p>}
      {item && <div className="space-y-2 break-words text-sm">
        <p>主题「{item.topic}」 · {item.day} 保存</p>
        <h3 className="font-medium">{item.title}</h3>
        <p className="break-all text-xs text-muted-foreground">{item.url}</p>
        <p className="max-h-40 overflow-auto whitespace-pre-wrap">{item.excerpt}</p>
        {done ? <p role="status">{item.selected ? '已加入长期素材。' : '已取消长期复用，原文和已有引用仍保留。'}</p>
          : <p>{item.selected
            ? '该资料已长期复用。取消后会保留原文、手机线索和已有引用，当天仍可参与选题。'
            : '加入后可跨天用于研读、选题和写稿，内容可能发给已配置的模型。撤回手机线索不会取消长期复用。'}</p>}
      </div>}
      <DialogFooter>
        <Button disabled={saving} onClick={() => close(attempted)} variant="ghost">{done ? '完成' : '取消'}</Button>
        {error && <Button onClick={() => retry(n => n + 1)}>重新核对复用状态</Button>}
        {item && !done && <Button disabled={saving} onClick={() => void confirm(item)}>
          {saving ? '正在保存…' : item.selected ? '确认取消长期复用' : '确认加入长期素材'}
        </Button>}
      </DialogFooter>
    </DialogContent>
  </Dialog>
}
