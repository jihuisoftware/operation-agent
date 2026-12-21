import { Button, Input } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { attributionWarning, bylineText } from './article-byline'
import type { TrialWebCheck } from './article-reader'

export interface Handoff {
  reconcile_only?: boolean
  version: string
  today: string
  reference?: string
}

export interface DuplicateHandoff {
  reference: string
  day: string
}

export function PendingCopy({ original }: { original: DuplicateHandoff }) {
  return <p role="status">同文样稿仍有手机交接待核对。请先处理 {original.day} 的样稿，核对编号 {original.reference}。结果不明时请勿换手机重发。</p>
}

export function OriginalOnly() {
  return <p role="status">这轮试运营已结束或变更，仅核对原交接。登记结果不会恢复试运营，也不会把作品计入新一轮。</p>
}

export function MigratedTrial({ state }: { state: 'pending' | 'applied' }) {
  return <p role="status">{state === 'pending'
    ? '相同样稿在迁移前已交接，结果不明。请在「业务与主题」点「查看迁移记录」，核对原手机及平台。'
    : '迁移记录显示相同样稿已发布，不能再次传送或登记。请到「业务与主题」查看迁移记录。'}</p>
}

export interface TrialSighting {
  url: string
  shares: number
}

export interface TrialReceipt {
  web_check?: TrialWebCheck
  id: string
  title: string
  platform: string
  published_day: string
  account: string
  url: string
}

interface Props {
  day: string
  handoff: Handoff
  evidence?: { revision: string; sightings: TrialSighting[] }
  submit: (fields: Record<string, string>) => Promise<void>
}

export function TrialReport({ day, handoff, submit, evidence }: Props) {
  const [checked, setChecked] = useState(false)
  const [url, setUrl] = useState('')
  const [selected, setSelected] = useState('')

  return <form className="space-y-2" onSubmit={event => {
    event.preventDefault()

    if (!checked) {return}
    const data = new FormData(event.currentTarget)
    setChecked(false)
    void submit({
      account_id: String(data.get('account')).trim(), url: String(data.get('url')).trim(),
      published_day: String(data.get('day')),
      ...(selected && selected === url && evidence
        ? { sighting_revision: evidence.revision }
        : { handoff_version: handoff.version })
    })
  }}>
    {handoff.reference && <p>试稿核对编号 · {handoff.reference}</p>}
    <p>请打开平台上的已发布作品核对。若结果不明，请勿重发或登记。</p>
    {evidence && <section aria-label="交接后的同文线索" className="space-y-2">
      <p>手机分享的网址与电脑保存的网页资料相符，资料标题和正文与样稿相同。可能是转载，请核对作者、日期和当前内容。</p>
      {evidence.sightings.map((item, index) => <div className="flex flex-wrap items-center gap-2" key={item.url}>
        <span className="break-all">{item.url}</span>
        <span className="text-xs text-muted-foreground">手机分享 {item.shares} 次</span>
        <Button onClick={() => {
          setUrl(item.url)
          setSelected(item.url)
          setChecked(false)
        }} size="sm" type="button" variant="outline">填入网址 {index + 1}</Button>
      </div>)}
    </section>}
    <div className="flex flex-wrap gap-2" onChange={() => setChecked(false)}>
      <label>发布账号标识
        <Input maxLength={128} name="account" placeholder="填写稳定账号 ID" required />
      </label>
      <label>实际发布日期
        <Input max={handoff.today} min={day} name="day" required type="date" />
      </label>
      <label>公开作品链接
        <Input maxLength={1200} name="url" onChange={event => setUrl(event.target.value)}
          placeholder="不要粘贴含登录凭据的链接" required type="url" value={url} />
      </label>
    </div>
    <label className="flex items-center gap-2">
      <input checked={checked} onChange={event => setChecked(event.target.checked)} type="checkbox" />
      已在平台核对账号、日期和作品
    </label>
    <Button disabled={!checked} size="sm" type="submit">登记已人工发布</Button>
  </form>
}

export function WebCheck({ check }: { check?: TrialWebCheck | null }) {
  if (!check) {return null}
  const result = check.state === 'same' ? '网页标题和正文与样稿一致' : '网页文字与样稿有差异，请核对原文，勿重复发布'
  const warning = attributionWarning(check)

  return <p className="text-sm">
    {result} · <time dateTime={check.observed_at}>{new Date(check.observed_at).toLocaleString('zh-CN')}</time>
    <span className="block text-xs text-muted-foreground">
      {check.byline ? bylineText(check) : '仅反映当时的公开正文预览，未核验账号和发布日期。'}
    </span>
    {warning && <strong className="block" role="status">{warning}</strong>}
  </p>
}

export function ReportedTrials({ items }: { items: TrialReceipt[] }) {
  if (!items.length) {return null}

  return <section aria-label="手机交接后的人工登记" className="space-y-2">
    <p className="font-medium">交接后已人工登记 · 最近 10 条以内</p>
    {items.map(item => <div className="break-all" key={item.id}>
      <p>{item.platform} · {item.title}</p>
      <p>{item.published_day} · 发布账号 {item.account}</p>
      <p className="text-muted-foreground">{item.url}</p>
      <WebCheck check={item.web_check} />
    </div>)}
  </section>
}
