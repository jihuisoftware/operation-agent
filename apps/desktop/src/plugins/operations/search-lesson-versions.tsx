import { Button, CopyButton, Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, formatTimestamp, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { PlatformOwner } from './manual-platforms'
import { type SearchQuality, VersionQuality } from './search-lesson-quality'
import { driftLabels, type SearchRule, validateRule } from './search-lesson-reader'
import { type ManualPlatform, type OperationScope, scopePath } from './workspace-state'

interface Metadata {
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
  site: string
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
  if (item.blocked) { return '已暂停 · ' + driftLabels[item.blocked] }

  return item.passes === 2 ? '已验证 · 仅单次使用' : `试跑已通过 ${item.passes}/2 次`
}

export function describeRule(rule: SearchRule) {
  return `${rule.path} · 参数 ${rule.parameter} · ${rule.layout === 'article' ? '文章卡片' : '列表'}`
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

export function SearchCatalog({ ctx, pages, owner, scope, topic }: CatalogProps) {
  const [open, setOpen] = useState(false)
  const [items, setItems] = useState<CatalogItem[]>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  async function show() {
    setLoading(true)
    setOpen(true)
    setError('')
    setItems(undefined)

    try {
      const result = await ctx.rest<{ items: CatalogItem[] }>(scopePath('/workspaces/search-lessons', scope), { owner })

      for (const item of result.items) { validateRule(item.template.rule) }
      setItems(result.items.filter(item => pages.some(page => page.id === item.site)))
    } catch (reason) {
      setError(String(reason))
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
        {error && <p role="alert">{error}</p>}
        {items?.length === 0 && <p>尚未保存搜索步骤。请打开手动平台，在运营画面中选择「学习搜索」。</p>}
        {items?.map(item => <div className="space-y-1 text-sm" key={item.site}>
          <strong>{pages.find(page => page.id === item.site)?.name} · 版本 {item.version}</strong>
          <p>{describe(item)}</p>
          <p className="text-muted-foreground">{describeRule(item.template.rule)}</p>
          <VersionQuality quality={item.quality} />
          <CopyButton label="复制搜索模板" text={() => templateText(item)}>复制搜索模板</CopyButton>
        </div>)}
        {Boolean(items?.length) && <p className="text-xs text-muted-foreground">成功率以此版本开始统计后获准执行的全部次数为分母。这里只统计步骤执行情况，不代表经营效果。打开「学习搜索」可查看历史版本。</p>}
      </DialogContent>
    </Dialog>
  </>
}
