import { Button, Input } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { attributionWarning, bylineText } from './article-byline'
import type { TrialWebCheck } from './article-reader'

export interface Handoff {
  version: string
  today: string
  reference?: string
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
  submit: (fields: Record<string, string>) => Promise<void>
}

export function TrialReport({ day, handoff, submit }: Props) {
  const [checked, setChecked] = useState(false)

  return <form className="space-y-2" onSubmit={event => {
    event.preventDefault()

    if (!checked) {return}
    const data = new FormData(event.currentTarget)
    setChecked(false)
    void submit({
      account_id: String(data.get('account')).trim(), url: String(data.get('url')).trim(),
      published_day: String(data.get('day')), handoff_version: handoff.version
    })
  }}>
    {handoff.reference && <p>试稿核对编号 · {handoff.reference}</p>}
    <p>请打开平台上的已发布作品核对。若结果不明，请勿重发或登记。</p>
    <div className="flex flex-wrap gap-2" onChange={() => setChecked(false)}>
      <label>发布账号标识
        <Input maxLength={128} name="account" placeholder="填写稳定账号 ID" required />
      </label>
      <label>实际发布日期
        <Input max={handoff.today} min={day} name="day" required type="date" />
      </label>
      <label>公开作品链接
        <Input maxLength={1200} name="url" placeholder="不要粘贴含登录凭据的链接" required type="url" />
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
