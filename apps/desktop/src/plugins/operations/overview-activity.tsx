import { Button, type CronBlueprintOwner, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { OverviewData } from './overview-data'

const modelRoles: Record<string, string> = {
  research: '信息采集', decision: '运营决策', topics: '选题策划', content: '内容写作',
  comment: '主动评论', learn: '专项学习', industry_public: '公开行业研读', industry_internal: '内部行业研读',
  site_reply: '网站评论拟稿',
  image: '图片生成', cover: '封面设计与审核', other: '其他或未标注'
}

export interface ModelUsage {
  tokens: number | null
  incomplete: boolean
  unpriced: boolean
  costs: Record<string, string>
  attempts?: number
  errors?: number
  prompt?: number
  output?: number
  cache_read?: number
  cache_write?: number
}

interface RoleUsage extends ModelUsage {
  role: string
}

export function modelRoleLabel(role: string) {
  return Object.hasOwn(modelRoles, role) ? modelRoles[role] : modelRoles.other
}

interface UsageReport {
  scope: OverviewData['scope']
  day: string
  items: RoleUsage[]
}

interface Props {
  ctx: PluginContext
  owner: CronBlueprintOwner
  data: OverviewData
}

export function UsageFacts({ item }: { item: ModelUsage }) {
  const amounts = Object.entries(item.costs).map(([unit, value]) => value + ' ' + unit)
  const usage = item.tokens === null ? [] : ['已知 ' + item.tokens.toLocaleString() + ' Token']
  const prices = amounts.length ? ['已知费用 ' + amounts.join('、')] : []

  if (item.incomplete) { usage.push('用量待核对') }

  if (item.unpriced) { prices.push('费用待核对') }

  return <>
    <p>{usage.join('，')}</p>
    <p>{prices.join('，')}</p>
    {item.attempts !== undefined && <p>已记录请求 {item.attempts} 次，报错 {item.errors} 次</p>}
    {item.prompt !== undefined && <p>输入 {item.prompt}（含缓存读取 {item.cache_read}、写入 {item.cache_write}），输出 {item.output}</p>}
  </>
}

function UsageLine({ item }: { item: RoleUsage }) {
  return <li className="space-y-1 border-t py-2">
    <h4 className="font-medium text-foreground">{modelRoleLabel(item.role)}</h4>
    <UsageFacts item={item} />
  </li>
}

function UsageCheck({ ctx, owner, data }: Props) {
  const [items, setItems] = useState<RoleUsage[]>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function read() {
    setBusy(true)
    setItems(undefined)
    setError('')

    try {
      const result = await ctx.rest<UsageReport>('/overview/model-usage?day=' + encodeURIComponent(data.day), { owner })

      if (result.day !== data.day || result.scope?.business_id !== data.scope?.business_id ||
          result.scope?.topic_id !== data.scope?.topic_id || !Array.isArray(result.items)) {
        setError('消耗记录与当前主题或日期不符，请刷新总览。')

        return
      }

      setItems(result.items)
    } catch {
      setError('暂时无法核对消耗，请稍后重试。')
    } finally {
      setBusy(false)
    }
  }

  return <div className="mt-2 space-y-2">
    <Button disabled={busy} onClick={() => void read()} size="sm" variant="outline">
      {busy ? '核对中…' : items ? '刷新各用途消耗' : '核对各用途消耗'}
    </Button>
    {error && <p role="alert">{error}</p>}
    {items && <section aria-label="模型消耗核对">
      <p>按核对时的本地回执统计。追加请求共用同一轮的用量回执，价格按币种分别合计。</p>
      {!items.length && <p>当日暂未记录模型消耗。</p>}
      <ul className="mt-2 grid gap-x-4 @[40rem]:grid-cols-2">
        {items.map(item => <UsageLine item={item} key={item.role} />)}
      </ul>
    </section>}
  </div>
}

export function ModelActivity({ ctx, owner, data }: Props) {
  const activity = data.model_activity
  const key = JSON.stringify([owner.connectionId, owner.profile, data.scope, data.day])

  if (!activity || !Object.keys(activity.roles).length) {return null}

  return <details className="text-xs text-muted-foreground">
    <summary className="cursor-pointer font-medium text-foreground">今日模型调用明细</summary>
    <ul className="my-2 flex flex-wrap gap-2">
      {Object.entries(activity.roles).map(([role, count]) =>
        <li className="rounded bg-muted/40 px-2 py-1" key={role}>{modelRoleLabel(role)} · {count} 次</li>)}
    </ul>
    <p>其中追加请求 {activity.followups} 次，不占日常额度 {activity.exempt} 次。两项可能重叠，服务商仍可能收费。</p>
    <p>统计本主题当日记录的调用尝试，包含图片生成。旧记录未标注的用途归入其他。</p>
    {data.supports_model_usage && <UsageCheck ctx={ctx} data={data} key={key} owner={owner} />}
  </details>
}
