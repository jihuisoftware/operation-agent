import { Button, CopyButton, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, formatTimestamp, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { PlatformOwner } from './manual-platforms'
import { type SearchQuality, VersionQuality } from './search-lesson-quality'
import { driftLabels, resultLayouts, type SearchRule, validateRule } from './search-lesson-reader'
import { type ManualPlatform, type OperationScope, scopePath } from './workspace-state'

interface Metadata {
  paused?: boolean
  quality?: SearchQuality
  version: number
  passes: number
  blocked?: keyof typeof driftLabels
  verified_at?: string
  restored_from?: number
}

export interface SavedVersion extends Metadata {
  rule: SearchRule
}

interface CatalogItem extends Metadata {
  article?: { version: number; passes: number; blocked?: boolean }
  site: string
  revision: number
  template: { schema: 1; intent: 'content.search'; surface: 'web'; rule: SearchRule }
}

interface CatalogProps {
  pages: ManualPlatform[]
  ctx: PluginContext
  owner: PlatformOwner
  scope: OperationScope
  topic: string
}

function describe(item: Metadata) {
  if (item.paused) { return '已停用 · 保留步骤和验证记录' }

  if (item.blocked) { return '已暂停 · ' + driftLabels[item.blocked] }

  return item.passes === 2 ? '已验证 · 仅单次使用' : `试跑已通过 ${item.passes}/2 次`
}

export function describeRule(rule: SearchRule) {
  return `${rule.path} · 参数 ${rule.parameter} · ${resultLayouts[rule.layout]}`
}

interface VersionsProps {
  history: SavedVersion[]
  busy: boolean
  restore: (version: number) => void
}

export function PreviousVersions({ history, busy, restore }: VersionsProps) {
  return <div aria-label="历史版本" className="space-y-2" role="region">
    <p>回退会保留当前版本。旧步骤需要重新通过两次试跑。</p>
    {history.map(item => <div className="flex flex-wrap items-center justify-between gap-2" key={item.version}>
      <div>
        <p>版本 {item.version} · {describeRule(item.rule)}</p>
        <p className="text-muted-foreground">
          {item.passes === 2 ? '曾通过验证' : '未通过验证'}
          {item.verified_at && ` · ${formatTimestamp(item.verified_at)}`}
          {item.blocked && ` · ${driftLabels[item.blocked]}`}
        </p>
        <VersionQuality quality={item.quality} />
      </div>
      {item.passes === 2 && <Button disabled={busy} onClick={() => restore(item.version)} size="sm" variant="outline">
        回退到版本 {item.version} 并重新验证
      </Button>}
    </div>)}
  </div>
}

function templateText(item: CatalogItem) {
  const { path, parameter, layout } = item.template.rule
  const rule = { path, parameter, layout }
  validateRule(rule)

  return JSON.stringify({ schema: 1, intent: 'content.search', surface: 'web', rule }, null, 2)
}

function articleStatus(item: CatalogItem) {
  const state = item.article

  if (!state) {return null}

  if (item.paused || item.blocked) {return '随搜索技能暂停'}

  if (state.blocked) {return '版式已变化，请重新示范'}

  return state.passes === 2 ? '已验证，逐次确认' : `试跑 ${state.passes}/2`
}

export function SearchCatalog({ ctx, pages, owner, scope, topic }: CatalogProps) {
  const [open, setOpen] = useState(false)
  const [items, setItems] = useState<CatalogItem[]>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [epoch, setEpoch] = useState<number>()
  const [notice, setNotice] = useState('')

  async function show() {
    setLoading(true)
    setOpen(true)
    setError('')
    setNotice('')
    setItems(undefined)

    try {
      const result = await ctx.rest<{ items: CatalogItem[]; epoch: number }>(scopePath('/workspaces/search-lessons', scope), { owner })

      for (const item of result.items) { validateRule(item.template.rule) }
      setEpoch(result.epoch)
      setItems(result.items.filter(item => pages.some(page => page.id === item.site)))
    } catch (reason) {
      setError(String(reason))
    } finally {
      setLoading(false)
    }
  }

  async function toggle(item: CatalogItem) {
    setLoading(true)
    setError('')
    setNotice('')

    try {
      const updated = await ctx.rest<CatalogItem>(scopePath('/workspaces/search-lessons', scope), {
        method: 'POST', owner, body: { action: item.paused ? 'resume' : 'pause', site: item.site,
          revision: item.revision, version: item.version, account: owner.account_id, epoch }
      })

      validateRule(updated.template.rule)

      if (updated.site !== item.site || updated.version !== item.version || updated.revision !== item.revision + 1 ||
        Boolean(updated.paused) === Boolean(item.paused)) { throw new Error('技能状态已变化，请重新查看') }

      setItems(previous => previous?.map(row => row.site === updated.site ? updated : row))
      setNotice(updated.paused ? '已停用。后续步骤不再获得许可，已发出的网页请求无法撤回。' :
        '已恢复此版本。每次试跑或搜索仍需单独确认。')
    } catch {
      setError('无法确认技能状态，请刷新列表后再操作。')
    } finally {
      setLoading(false)
    }
  }

  return <>
    <Button disabled={loading} onClick={() => void show()} size="sm" variant="ghost">搜索技能</Button>
    <Dialog onOpenChange={setOpen} open={open}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{topic} · 搜索技能</DialogTitle>
          <DialogDescription>仅列出当前主题保存的步骤。复制的模板不含网站地址、账号、关键词、结果或执行权限。</DialogDescription>
        </DialogHeader>
        {loading && <p role="status">正在读取规则…</p>}
        {error && <p role="alert">{error} <Button disabled={loading} onClick={() => void show()} size="sm" variant="link">刷新列表</Button></p>}
        {notice && <p role="status">{notice}</p>}
        {items?.length === 0 && <p>尚未保存搜索步骤。请打开手动平台，在运营画面中选择「学习搜索」。</p>}
        {items?.map(item => <div className="space-y-1 text-sm" key={item.site}>
          <strong>{pages.find(page => page.id === item.site)?.name} · 版本 {item.version}</strong>
          <p>{describe(item)}</p>
          <p className="text-muted-foreground">{describeRule(item.template.rule)}</p>
          {item.article && <p>公开正文 · 版本 {item.article.version} · {articleStatus(item)}</p>}
          <VersionQuality quality={item.quality} />
          {!item.blocked && Number.isSafeInteger(epoch) && Number.isSafeInteger(item.revision) &&
            <Button disabled={loading || !!error} onClick={() => void toggle(item)} size="sm" variant="outline">
              {item.paused ? '恢复此技能' : '停用此技能'}
            </Button>}
          <CopyButton label="复制搜索模板" text={() => templateText(item)}>复制搜索模板</CopyButton>
        </div>)}
        {Boolean(items?.length) && <p className="text-xs text-muted-foreground">成功率以此版本开始统计后获准执行的全部次数为分母。这里只统计步骤执行情况，不代表经营效果。打开「学习搜索」可查看历史版本。</p>}
      </DialogContent>
    </Dialog>
  </>
}
