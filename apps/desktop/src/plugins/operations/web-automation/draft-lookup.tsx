import { Button, formatTimestamp, Input } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { type DraftObservation, observationText } from '../draft-observation'
import { sensitiveLessonText } from '../lesson-privacy'

import { type DraftSample, inspectDraft } from './draft-fields'
import { fieldCount } from './draft-length'
import { type TransferContext, uncertain } from './draft-transfer'

export interface DraftLength {
  stored_at?: string
  training_version?: number
  public_check?: DraftObservation
  option?: string
  transfer?: 'filled' | 'uncertain'
  title: string
  title_units: number
  body_units: number
}

export interface LookupRequest {
  query: string
  cursors: number[]
}

export interface LookupPage extends LookupRequest {
  next: number | null
}

interface Result {
  drafts: DraftLength[]
  next_before: number | null
  review: string
  issued: number
}

export async function searchDrafts(context: TransferContext, request: LookupRequest, prior: { issued: number; review: string }) {
  const { api, check, guest, origin, site, sample, payload } = context
  const before = request.cursors.at(-1) ?? 0
  const result = await api<Result>('/worker/draft-lesson', { ...payload, action: 'lookup', query: request.query, before })
  check()
  const live = await inspectDraft(guest, origin, site)
  check()
  const next = result.next_before

  if (
    JSON.stringify(live) !== JSON.stringify(sample) ||
    result.review !== prior.review || result.issued !== prior.issued || Date.now() >= (prior.issued + 90) * 1000 ||
    !Array.isArray(result.drafts) || result.drafts.length > 10 ||
    (next !== null && (!Number.isSafeInteger(next) || next <= 0 || (before > 0 && next >= before)))
  ) {
    throw Error('查找结果已失效，请重新识别空白草稿页。')
  }

  return { drafts: result.drafts, lookup: { ...request, next } }
}

interface Props {
  drafts?: DraftLength[]
  lookup?: LookupPage
  supported: boolean
  limits: DraftSample['limits']
  busy: boolean
  run: (action: 'compare' | LookupRequest | { option: string }) => Promise<void>
}

interface DraftChoiceProps {
  item: DraftLength
  limits: DraftSample['limits']
  run: Props['run']
}

function DraftChoice({ item, limits, run }: DraftChoiceProps) {
  const { option } = item

  if (item.public_check) {
    return (
      <p>
        最近核对 · {new Date(item.public_check.observed_at).toLocaleString('zh-CN')} ·{' '}
        {observationText(item.public_check)}
      </p>
    )
  }

  if (item.transfer) {
    return (
      <p>
        {item.transfer === 'filled' ? '曾填入网页，请手动核对是否保存。' : uncertain}
        若已手动发布，请打开作品后点「接管并识别公开作品页」，也可在「学习搜索」中搜索并预览正文。
      </p>
    )
  }

  if (
    !option ||
    (limits.title >= 0 && item.title_units > limits.title) ||
    (limits.body >= 0 && item.body_units > limits.body)
  ) {
    return null
  }

  return (
    <Button onClick={() => void run({ option })} size="sm" variant="outline">
      预览并核对填写
    </Button>
  )
}

export function LengthCheck({ drafts, lookup, supported, limits, busy, run }: Props) {
  const [text, setText] = useState(lookup?.query ?? '')
  const query = text.trim()
  const invalid = sensitiveLessonText(query, 'keyword')
  const edited = query !== (lookup?.query ?? '')

  return (
    <section aria-label="本地草稿长度" className="space-y-2">
      <Button disabled={busy} onClick={() => void run('compare')} size="sm" variant="outline">
        {lookup ? '返回最近草稿和训练稿' : '核对本地草稿长度'}
      </Button>
      <p>
        {lookup ? '按标题查找本主题的公开普通草稿，按入库顺序从新到旧排列。' : '核对当前主题最近 10 篇中的公开稿件和主动选定的本站训练稿。'}
        只有单独确认填写后，网页才会收到所选稿件的标题和正文。
      </p>
      {supported && (
        <form className="space-y-1" onSubmit={event => {
          event.preventDefault()

          if (!busy && !invalid) {void run({ query, cursors: [] })}
        }}>
          <div className="flex flex-wrap items-center gap-2">
            <div className="min-w-36 flex-1">
              <Input aria-label="普通草稿标题" autoComplete="off" disabled={busy} maxLength={200}
                onChange={event => setText(event.target.value)} placeholder="输入部分标题，留空查看全部" value={text} />
            </div>
            <Button disabled={busy || invalid} size="sm" type="submit" variant="outline">查找普通草稿</Button>
          </div>
          {invalid && <p role="alert">请只输入普通标题文字，勿输入个人信息或密钥。</p>}
        </form>
      )}
      {!edited && drafts && (
        <div role="status">
          <p>本次核对按网页输入框声明的上限计算，部分表情占两位。网站还可能有其他限制。</p>
          {drafts.length === 0 && <p>{lookup ? '没有匹配的公开普通草稿。' : '没有可核对的公开草稿。'}</p>}
          <ol className="space-y-1">
            {drafts.map((item, index) => (
              <li className="break-words" key={index}>
                {item.training_version && <p className="text-xs">本站训练稿 · 第 {item.training_version} 版</p>}
                <strong>{item.title}</strong>
                {item.stored_at && <p className="text-xs text-muted-foreground">保存于 {formatTimestamp(item.stored_at)}</p>}
                <p>
                  标题 {fieldCount(item.title_units, limits.title)} · 正文 {fieldCount(item.body_units, limits.body)}
                </p>
                <DraftChoice item={item} limits={limits} run={run} />
              </li>
            ))}
          </ol>
          {lookup && (
            <div className="flex flex-wrap items-center gap-2">
              <Button disabled={busy || !lookup.cursors.length}
                onClick={() => void run({ query, cursors: lookup.cursors.slice(0, -1) })} size="sm" variant="outline">上一页</Button>
              <span>普通草稿 · 第 {lookup.cursors.length + 1} 页</span>
              <Button disabled={busy || !lookup.next} onClick={() => {
                if (lookup.next) {void run({ query, cursors: [...lookup.cursors, lookup.next] })}
              }} size="sm" variant="outline">下一页</Button>
            </div>
          )}
        </div>
      )}
    </section>
  )
}
