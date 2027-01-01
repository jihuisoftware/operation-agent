import { Badge, Button, Checkbox, Input, type PluginContext, Textarea } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { genres, modes } from './creative-settings'
import { SourceDetail } from './source-detail'
import { judgment, type Sharing, TopicValue } from './topic-value'

export interface CreativeBrief {
  sharing?: Sharing
  mode: keyof typeof modes
  revision: string
  primary_title: string
  primary_id?: string
  peer_visual?: string
  peer_day?: string
  technique: string
  rhythm?: string
  image_role?: string
  intent: string
  scene: string
  focus: string
  route: string
  need: string
  avoid: string
  observation: string
  asset_id: string
  missing: string
  limit: number
}

interface CreativeResult {
  consistent?: boolean
  reason?: string
  quote?: string
  suggestion?: string
  naturalness?: string
}
interface EditorProps {
  title: string
  card: CreativeBrief
  assets: { id: string; name: string }[]
  pending: boolean
  choose: (changes: Record<string, unknown>) => void
}

function Summary({ card }: { card: CreativeBrief }) {
  return <div className="space-y-1 text-sm">
    <p>{modes[card.mode]} · {card.scene} · {card.route === 'light' ? '轻量短帖' : '专业写稿'}{card.limit ? ' · 最多 ' + card.limit + ' 字' : ''}</p>
    {card.primary_title && <p>主参考：《{card.primary_title}》</p>}
    {card.peer_day && <p>研究于 {card.peer_day} · 参考图{card.peer_visual || '未核验'}</p>}
    {card.technique && <p>借鉴写法：{card.technique}</p>}
    {card.rhythm && <p>节奏与留白：{card.rhythm}</p>}
    {card.image_role && <p>图文分工：{card.image_role}</p>}
    <p>目的：{card.intent} · 重点：{card.focus}</p>
    {card.avoid && <p>避免：{card.avoid}</p>}
    {card.observation && <p>已确认素材：{card.observation}</p>}
  </div>
}

export function CardEditor({ card, title, assets, pending, choose }: EditorProps) {
  const [value, change] = useState({
    title, scene: card.scene, intent: card.intent, focus: card.focus, avoid: card.avoid, limit: card.limit,
    observation: card.observation, asset_id: card.asset_id, confirmed: false
  })

  const needsConsent = Boolean(value.asset_id || value.observation)
  const validAsset = !value.asset_id || assets.some(asset => asset.id === value.asset_id)
  const needsRecord = ['实拍', '记录'].includes(card.need) || card.sharing?.decision === '待补素材'

  const valid = value.title.trim() && value.focus.trim() && value.intent.trim() &&
    validAsset && (card.need !== '实拍' || value.asset_id) && ((!value.asset_id && !needsRecord) || value.observation.trim()) &&
    (!needsConsent || value.confirmed)

  const state = judgment(card)
  const action = state === '本轮跳过' ? '恢复并锁定本篇' : state === '待本人判断' && card.sharing ? '确认看点并锁定本篇' : '锁定本篇创作卡'

  return <details className="space-y-3">
    <summary className="cursor-pointer font-medium">创作卡 · {card.scene} · {action}</summary>
    <Summary card={card} />
    {!validAsset && <p role="alert">原配图不可用，请重新选择并确认。</p>}
    <fieldset className="grid gap-3 text-sm sm:grid-cols-2" disabled={pending}>
      <label>本篇选题<Input maxLength={200} onChange={event => change({ ...value, title: event.target.value })} value={value.title} /></label>
      <label>本篇类型
        <select className="ml-2 bg-background" onChange={event => change({ ...value, scene: event.target.value })} value={value.scene}>
          {genres.map(scene => <option key={scene}>{scene}</option>)}
        </select>
      </label>
      <label>表达目的<Input maxLength={160} onChange={event => change({ ...value, intent: event.target.value })} value={value.intent} /></label>
      <label>只说一件事<Input maxLength={160} onChange={event => change({ ...value, focus: event.target.value })} value={value.focus} /></label>
      <label>不要加什么<Input maxLength={160} onChange={event => change({ ...value, avoid: event.target.value })} value={value.avoid} /></label>
      <label>字数上限（0 为自动）<Input max={900} min={0} onChange={event => change({ ...value, limit: Number(event.target.value) })} type="number" value={value.limit} /></label>
      <label>个人素材
        <select className="block w-full bg-background" onChange={event => change({ ...value, asset_id: event.target.value, confirmed: false })} value={value.asset_id}>
          <option value="">从已授权图片中选择</option>
          {assets.map(asset => <option key={asset.id} value={asset.id}>{asset.name}</option>)}
        </select>
      </label>
      <label>真实观察与画面<Textarea maxLength={300} onChange={event => change({ ...value, observation: event.target.value, confirmed: false })} rows={2} value={value.observation} /></label>
      {needsConsent && <label className="flex items-center gap-2 sm:col-span-2">
        <Checkbox checked={value.confirmed} onCheckedChange={checked => change({ ...value, confirmed: checked === true })} />
        确认所填观察属实，所选素材为本人有权使用的实拍
      </label>}
      <Button disabled={!valid} onClick={() => choose(value)} size="sm">{action}</Button>
    </fieldset>
  </details>
}

interface RecordProps {
  ctx?: PluginContext
  unavailable?: unknown
  topic: unknown
  quality: unknown
  previous?: unknown
  release?: unknown
  excluded?: string[]
}

function ReferenceButton({ ctx, source }: { ctx: PluginContext; source: string }) {
  const [open, setOpen] = useState(false)

  return <>
    <Button onClick={() => setOpen(true)} size="sm" variant="link">查看主参考与来源链接</Button>
    {open && <SourceDetail ctx={ctx} identity={source} onClose={() => setOpen(false)} />}
  </>
}

export function CreativeRecord({ ctx, unavailable, topic, quality, excluded, previous, release }: RecordProps) {
  const card = (topic as { creative_brief?: CreativeBrief } | undefined)?.creative_brief
  const notice = unavailable ? <p className="text-sm" role="status">{String(unavailable)}</p> : null

  if (!card) { return notice }
  const check = (quality as { creative_check?: CreativeResult } | undefined)?.creative_check
  const before = previous as { title: string; body: string } | undefined
  const decision = release as { state: string; reviewer?: string } | undefined

  return <details className="space-y-2 break-words text-sm">
    <summary className="cursor-pointer font-medium">
      {card.mode === 'peer' ? '运营研究应用记录' : '创作卡记录'}{' '}
      <Badge variant={check?.consistent ? 'success' : 'muted'}>{check?.consistent ? '方向一致' : check ? '需核对' : '未核验'}</Badge>
    </summary>
    {card.sharing && <TopicValue card={card} />}
    <Summary card={card} />
    {notice ?? (ctx && card.primary_id && <ReferenceButton ctx={ctx} key={card.primary_id} source={card.primary_id} />)}
    {before && <details>
      <summary className="cursor-pointer">对照上次修改前的文案</summary>
      <strong>{before.title}</strong>
      <p className="whitespace-pre-wrap">{before.body}</p>
    </details>}
    {excluded?.map(reason => <p className="text-muted-foreground" key={reason}>{reason}</p>)}
    {check?.reason && <p>审核依据：{check.reason}</p>}
    {check?.quote && <p>原句：{check.quote}</p>}
    {check?.suggestion && <p>修改建议：{check.suggestion}</p>}
    {check?.naturalness && <p>自然度：{check.naturalness}</p>}
    <p className="text-xs text-muted-foreground">{decision?.reviewer === 'human' && decision.state !== 'cancelled'
      ? '此版本已由本人审核确认，实际发布状态见排期。' : '方向一致不代表已批准发布。试点稿件需人工确认。'}</p>
  </details>
}
