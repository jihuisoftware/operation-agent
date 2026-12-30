import { Button, Checkbox, Input, type PluginContext, Textarea } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import type { useWritingPreferences } from './use-writing-preferences'

export const genres = ['日常记录', '趣事分享', '互动求助', '经验分享', '知识科普', '产品介绍']
export const modes = { legacy: '沿用现有', auto: '自主创作', peer: '运营研究驱动', example: '范文驱动', expert: '专业资料驱动' }
const choices = {
  legacy: '保持原有选题、写稿和审核方式。',
  auto: '以账号目标与可用素材构思，不要求指定参考。',
  peer: '先启用运营研究。每篇只学一条主参考的表达方式，不借用他人的经历。',
  example: '从同类型的指定范文学习口吻和节奏。无匹配范文时提示待补。',
  expert: '保留专业提纲，按有效资料核对重要结论、数据和适用条件。'
}

export interface Creation {
  mode: keyof typeof modes
  ratios: Record<string, number>
  persona: string
  background: string
  avoid: string
  limit: number
  study_images: boolean
  vision: boolean
}

export interface EditPair { scene: string; before: string; after: string; avoid_only?: boolean }
type Model = ReturnType<typeof useWritingPreferences>

interface PairFormProps {
  pairs: EditPair[]
  initialScene?: string
  revision?: { before: string; after: string }
  save: (entry: EditPair & { remove?: boolean }) => Promise<boolean | void>
}

export function PairForm({ pairs, initialScene, revision, save }: PairFormProps) {
  const [scene, setScene] = useState(initialScene && genres.includes(initialScene) ? initialScene : '')
  const [before, setBefore] = useState('')
  const [after, setAfter] = useState('')
  const [avoid, setAvoid] = useState(false)
  const valid = scene && before.trim() && (avoid || (after.trim() && before.trim() !== after.trim()))

  async function submit() {
    if (!valid) { return }
    const ok = await save({ scene, before: before.trim(), after: avoid ? '' : after.trim(), ...(avoid && { avoid_only: true }) })
    if (ok) {
      setBefore('')
      setAfter('')
      setAvoid(false)
    }
  }

  return (
    <details className="space-y-3">
      <summary className="cursor-pointer font-medium">我的修改示范 · {pairs.length}</summary>
      <p className="text-xs text-muted-foreground">确认后存入创作偏好，只用于同类型试写和新稿。单篇纠错请留在批改中。每句最多 160 字，同类型的相同原句会更新已有记录。</p>
      {revision && <Button onClick={() => { setBefore(revision.before); setAfter(revision.after); setAvoid(false) }}
        size="sm" variant="outline">带入这次手改</Button>}
      <div className="grid items-end gap-2 @lg:grid-cols-2">
        <label>原句<Input maxLength={160} onChange={event => setBefore(event.target.value)} value={before} /></label>
        {!avoid && <label>我的改法<Input maxLength={160} onChange={event => setAfter(event.target.value)} value={after} /></label>}
        <label className="flex items-center gap-2">
          <Checkbox checked={avoid} onCheckedChange={value => setAvoid(value === true)} />
          我不喜欢这种表达
        </label>
        <label>适用类型
          <select className="ml-2 bg-background" onChange={event => setScene(event.target.value)} value={scene}>
            <option disabled value="">请选择</option>
            {genres.map(value => <option key={value}>{value}</option>)}
          </select>
        </label>
        <Button disabled={!valid} onClick={() => void submit()} size="sm" variant="outline">{avoid ? '确认以后避免' : '确认加入示范'}</Button>
      </div>
      {pairs.map((pair, index) => (
        <div className="flex items-center gap-3" key={index}>
          <p className="min-w-0 flex-1 break-words">{pair.scene} · {pair.avoid_only ? '避免使用「' + pair.before + '」' : pair.before + ' → ' + pair.after}</p>
          <Button onClick={() => void save({ ...pair, remove: true })} size="sm" variant="ghost">移除</Button>
        </div>
      ))}
    </details>
  )
}

function MediaConsent({ value, change }: { value: Creation; change: (next: Creation) => void }) {
  return (
    <div className="space-y-2 bg-muted/40 p-3 text-sm">
      <label className="flex items-center gap-2">
        <Checkbox checked={value.study_images} onCheckedChange={checked => change({ ...value, study_images: checked === true, vision: false })} />
        允许研究公开静态配图（每篇最多两张）
      </label>
      <label className="flex items-center gap-2">
        <Checkbox checked={value.vision} disabled={!value.study_images} onCheckedChange={checked => change({ ...value, vision: checked === true })} />
        同意将研究配图缩略图发送给配置的视觉模型
      </label>
      <p className="text-xs text-muted-foreground">开启后可能重新读取已有笔记，计入来源额度。视觉分析每批最多增加一次模型请求，计入费用。未授权或不可用时只研究文字，不把同行配图用于发布。</p>
    </div>
  )
}

interface AdvancedProps {
  model: Model
  changed: boolean
  value: Creation
  total: number
  setValue: (value: Creation) => void
}

function AdvancedSettings({ model, changed, value, total, setValue }: AdvancedProps) {
  const preset = (mix: number[]) => setValue({
    ...value, ratios: Object.fromEntries(genres.map((key, index) => [key, mix[index]]))
  })

  return (
    <details className="space-y-3">
      <summary className="cursor-pointer font-medium">高级设置 · 真实背景、篇幅、比例与图片授权</summary>
      <p className="text-muted-foreground">目标受众沿用工作计划中的设置，当前为「{model.data?.audience || '未指定'}」。</p>
      {value.mode === 'peer' && <>
        <MediaConsent change={setValue} value={value} />
        {!changed && model.data?.preferred_source && <p>
          今天已指定主参考，次日恢复自动选择。
          <Button onClick={() => void model.run('creative_reference', { choice: 'reset', source_id: model.data?.preferred_source })} size="sm" variant="ghost">取消指定</Button>
        </p>}
      </>}
      <div className="grid gap-3 @xl:grid-cols-2">
        <label>不喜欢的写法<Input maxLength={160} onChange={event => setValue({ ...value, avoid: event.target.value })} placeholder="如：不强行提问，不复述搜索过程" value={value.avoid} /></label>
        <label>已确认的真实背景<Textarea maxLength={300} onChange={event => setValue({ ...value, background: event.target.value })} placeholder="只写愿意提供给模型的内容，未确认的经历留空" rows={2} value={value.background} /></label>
        <label>正文字数上限（0 表示随类型决定）<Input max={900} min={0} onChange={event => setValue({ ...value, limit: Number(event.target.value) })} type="number" value={value.limit} /></label>
      </div>
      <p>近期内容目标 · 合计 {total}%{total !== 100 && '，请调整至 100%'}</p>
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => preset([30, 25, 25, 15, 5, 0])} size="sm" variant="outline">偏日常</Button>
        <Button onClick={() => preset([0, 0, 10, 30, 45, 15])} size="sm" variant="outline">偏专业</Button>
      </div>
      <div className="grid grid-cols-2 gap-3 @md:grid-cols-3 @3xl:grid-cols-6">
        {genres.map(scene => <label key={scene}>{scene} %
          <Input max={100} min={0} onChange={event => setValue({ ...value, ratios: { ...value.ratios, [scene]: Number(event.target.value) } })} type="number" value={value.ratios[scene]} />
        </label>)}
      </div>
      <p className="text-xs text-muted-foreground">占比按近期 20 篇动态平衡，不强行凑数。0% 不自动推荐。保存后请在选题中重新生成创作卡。</p>
    </details>
  )
}

export function CreativeSettings({ initial, model }: { initial: Creation; model: Model }) {
  const [draft, setValue] = useState<Creation>()
  const recommended = !draft && model.data?.suggest_peer && initial.mode === 'legacy'
  const value: Creation = draft ?? (recommended ? { ...initial, mode: 'peer' } : initial)
  const active = value.mode !== 'legacy'
  const total = Object.values(value.ratios).reduce((sum, amount) => sum + amount, 0)
  const changed = JSON.stringify(value) !== JSON.stringify(initial)
  const { setCreationDirty } = model
  const dirty = changed && !recommended
  useEffect(() => {
    setCreationDirty(dirty)
    return () => setCreationDirty(false)
  }, [dirty, setCreationDirty])

  return (
    <details className="mx-5 mt-4 space-y-4 border-y py-3 text-sm">
      <summary className="cursor-pointer font-medium">创作策略 · {modes[initial.mode]}{recommended ? ' · 运营研究驱动待确认' : changed ? ' · 未保存' : ''}</summary>
      <fieldset className="grid gap-3" disabled={!!model.busy || !model.data?.active || model.dirty}>
        {recommended && <p role="status">已按「运营研究与写稿」预选研究驱动。保存后每篇只借鉴一条主参考，缺素材会等待补充。保存前仍沿用现有写法。</p>}
        <div className="flex flex-wrap items-center gap-2">
          <label>创作依据
            <select className="ml-2 bg-background" onChange={event => setValue({ ...value, mode: event.target.value as Creation['mode'], study_images: false, vision: false })} value={value.mode}>
              {Object.entries(modes).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
            </select>
          </label>
        </div>
        <p className="text-muted-foreground">{choices[value.mode]}{active && ' 新策略稿均需人工确认，不自动发布。'}</p>
        {active && <>
          <label>账号身份和说话方式<Input maxLength={160} onChange={event => setValue({ ...value, persona: event.target.value })} placeholder="如：普通养宠人，喜欢用短句吐槽" value={value.persona} /></label>
          <AdvancedSettings changed={changed} model={model} setValue={setValue} total={total} value={value} />
        </>}
        <div className="flex gap-2">
          <Button disabled={!changed || total !== 100} onClick={() => void model.run('creation', { creation: value })} size="sm">保存创作策略</Button>
          <Button disabled={!changed} onClick={() => setValue(initial)} size="sm" variant="ghost">还原</Button>
        </div>
        {active && !changed && <PairForm pairs={model.data?.creative_edits ?? []} save={entry => model.run('creative_edit', { ...entry })} />}
      </fieldset>
      {model.dirty && <p>请先保存或撤销下方偏好修改。</p>}
    </details>
  )
}

export interface PeerStudy {
  day: string
  likes: string
  technique: string
  angle: string
  card?: {
    scene: string; intent: string; focus: string; need: string; avoid: string; visual: string
    fit_reason?: string; rhythm?: string; image_role?: string
    characters: number; paragraphs: number; questions: number; tags_only: boolean; incomplete: boolean
    pages: { page: number; detail: string; relation: string; title_addition?: string; unknown: string }[]
  }
}

export function StudyChoice({ ctx, study, source }: { ctx: PluginContext; study: PeerStudy; source: string }) {
  const [status, setStatus] = useState('')
  const [busy, setBusy] = useState(false)
  const card = study.card
  async function save(choice: string) {
    setBusy(true)
    try {
      const prefs = await ctx.rest<{ stamp: string; creation?: Creation }>('/writing-preferences?platform=xiaohongshu')
      if (prefs.creation?.mode !== 'peer') {
        setStatus('请先在创作偏好中启用运营研究驱动')
        return
      }
      await ctx.rest('/writing-preferences', { method: 'PUT', body: {
        platform: 'xiaohongshu', action: 'creative_reference', stamp: prefs.stamp, source_id: source, choice
      } })
      setStatus(choice === 'prefer' ? '已指定主参考，请前往选题重新生成' : choice === 'ignore' ? '不再作为主参考' : '已恢复自动选择')
    } catch (reason) {
      setStatus(String(reason))
    } finally { setBusy(false) }
  }

  return <>
    {card && <div className="space-y-1">
      <p>{card.scene} · {card.intent} · {card.visual}</p>
      <p>正文 {card.characters} 字 · {card.paragraphs} 段 · {card.questions} 个问句{card.incomplete ? ' · 读取不完整' : card.tags_only ? ' · 仅有标签' : ''}</p>
      <p>重点：{card.focus || '待确认'} · 需要：{card.need}</p>
      {card.fit_reason && <p>适合本账号的原因：{card.fit_reason}</p>}
      {card.rhythm && <p>节奏与留白：{card.rhythm}</p>}
      {card.image_role && <p>图文分工：{card.image_role}</p>}
      {card.avoid && <p>不添加：{card.avoid}</p>}
      {card.pages.map(page => <p key={page.page}>图 {page.page}：{page.detail} · {page.relation}
        {page.title_addition && ' · 标题补充：' + page.title_addition} · 未核实：{page.unknown || '未说明'}</p>)}
    </div>}
    <div className="flex flex-wrap gap-2">
      <Button disabled={busy} onClick={() => void save('prefer')} size="sm">以此创作</Button>
      <Button disabled={busy} onClick={() => void save('ignore')} size="sm" variant="outline">不参考</Button>
      <Button disabled={busy} onClick={() => void save('reset')} size="sm" variant="ghost">恢复自动选择</Button>
    </div>
    {status && <p role="status">{status}</p>}
  </>
}
