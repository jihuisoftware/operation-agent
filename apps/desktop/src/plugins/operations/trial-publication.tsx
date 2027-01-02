import { Button, Input, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { rejected } from './measurement-requests'

export interface Reporting {
  version: string
  today: string
  timezone: string
}

interface Props {
  day: string
  bound?: string
  review: Reporting
  submit: (fields: Record<string, string>) => Promise<void>
}

export function TrialPublication({ day, bound, review, submit }: Props) {
  const [checked, setChecked] = useState(false)

  return <form className="space-y-2" onSubmit={event => {
    event.preventDefault()

    if (!checked) { return }
    const data = new FormData(event.currentTarget)
    setChecked(false)
    void submit({
      report_version: review.version,
      account_id: bound || String(data.get('account')).trim(),
      published_day: String(data.get('day')),
      url: String(data.get('url')).trim(),
      confirmed: 'yes'
    })
  }}>
    <p className="text-xs text-muted-foreground">按主题时区 {review.timezone} 填写实际发布日期。只登记已发布的作品，不会发帖。</p>
    <div className="flex flex-wrap items-end gap-2" onChange={() => setChecked(false)}>
      {bound ? <p>发布账号 · {bound}</p> : (
        <label className="flex flex-col gap-1 text-sm">发布账号标识
          <Input maxLength={128} name="account" placeholder="填写稳定账号 ID，请勿填写密码" required />
        </label>
      )}
      <label className="flex flex-col gap-1 text-sm">实际发布日期
        <Input max={review.today} min={day} name="day" required type="date" />
      </label>
      <label className="flex min-w-0 flex-1 flex-col gap-1 text-sm">公开作品链接
        <Input maxLength={1200} name="url" placeholder="在平台核对后粘贴链接" required type="url" />
      </label>
    </div>
    <label className="flex items-center gap-2">
      <input checked={checked} onChange={event => setChecked(event.target.checked)} type="checkbox" />
      已在平台核对账号、实际发布日期和作品链接
    </label>
    <Button disabled={!checked} type="submit">登记已人工发布</Button>
  </form>
}

interface PublicationReceipt {
  content_id: string
  account_id: string
  url: string
  day: string
  publication_timezone: string
  after_handoff: boolean
}

interface SampleReceipt {
  content_id: string
  state: string
  revision: number
}

function matches(receipt: PublicationReceipt | SampleReceipt, key: string,
  fields: Record<string, string>, action: string, revision: number) {
  if (receipt?.content_id !== key) { return false }

  if (action !== 'report') { return 'state' in receipt && receipt.state === 'recorded' && receipt.revision === revision + 1 }

  return 'account_id' in receipt && receipt.account_id === fields.account_id && receipt.url === fields.url &&
    receipt.day === fields.published_day && receipt.publication_timezone && receipt.after_handoff === false
}

export async function reportPublication(ctx: PluginContext, key: string, revision: number,
  epoch?: number, topic?: string, fields?: Record<string, string>, action: 'report' | 'sample' | 'correct_sample' = 'report') {
  if (!topic || epoch === undefined || !fields?.report_version) { throw new Error('请刷新样稿后重新核对') }
  const path = '/operator/trials/' + key

  const reference = { epoch, target_topic:topic, report_version:fields.report_version,
    report_id:crypto.randomUUID().replaceAll('-', '') }

  try {
    const receipt = await ctx.rest<PublicationReceipt | SampleReceipt>(path, {
      method:'POST', body:{ ...fields, ...reference, action, revision }
    })

    if (matches(receipt, key, fields, action, revision)) { return }
  } catch (reason) {
    if (rejected(reason)) { throw reason }
  }

  // Never repeat a write when only its response may have been lost.
  const status = await ctx.rest<{ state: string }>(path, {
    method:'POST', body:{ ...reference, action: action + '_status' }
  }).catch(() => null)

  if (status?.state === 'recorded') { return }

  if (action !== 'report') {
    throw new Error(status?.state === 'conflict' ? '指标回执与本次提交不符，请核对读数，不要重复登记。'
      : '本次指标登记尚未确认，请刷新后核对读数，不要重复登记。')
  }

  if (status?.state === 'conflict') { throw new Error('这篇样稿已有其他登记，请核对原记录，不要重复发布。') }
  throw new Error('本次登记尚未确认，请刷新后核对已有作品和登记记录，不要重复发布。')
}
