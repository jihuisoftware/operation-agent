import { Button, Input } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { TrialWebCheck } from './article-reader'
import { type MetricSample, SampleFields, SampleTime } from './metric-samples'
import { basisWarning, type TrialBasis, TrialBasisReview } from './trial-basis'
import { type Reporting, TrialPublication } from './trial-publication'
import { type DuplicateHandoff, type Handoff, MigratedTrial, OriginalOnly, PendingCopy, TrialReport, WebCheck } from './trial-report'

export interface TrialDraft {
  basis?: TrialBasis
  id: string
  topic_id: string
  day: string
  title: string
  body: string
  platform: string
  metric?: string
  review_on?: string
  content_id?: string
  trial_started?: string
  restored_trial?: boolean
  account?: string
  publication_account?: string
  publication_url?: string
  handoff?: Handoff | null
  duplicate_handoff?: DuplicateHandoff
  transfer_block?: 'pending' | 'applied'
  inactive_trial?: boolean
  unverified_handoff?: boolean
  after_handoff?: boolean
  web_check?: TrialWebCheck | null
  publication_day?: string
  publication_timezone?: string
  reporting?: Reporting
  revision: number
  measurements?: Measurement[]
}
interface Measurement extends MetricSample {
  day: string
  id: string
  name: string
  value: number
  unit: string
  definition: string
  window_hours?: number | null
}
interface Props {
  row: TrialDraft
  change: (action: string, fields: Record<string, string>) => Promise<void>
}

function TrialSummary({ row }: Pick<Props, 'row'>) {
  return <>
    <summary className="cursor-pointer">
      {row.day} · {row.platform} · {row.title}
      {basisWarning(row.basis) && ' · 依据需复核'}
      {row.handoff && ' · 手机交接待核对'}
      {row.duplicate_handoff && ' · 已有同文交接'}
      {row.transfer_block && ' · 已有迁移记录'}
      {row.unverified_handoff && ' · 需核对原稿'}
      {row.after_handoff && ' · 交接后已人工登记'}
      {row.publication_url && !row.after_handoff && ' · 已登记'}
    </summary>
    {row.basis && <TrialBasisReview basis={row.basis} reported={Boolean(row.publication_url)} />}
    <p className="whitespace-pre-wrap">{row.body}</p>
    <p>
      {row.handoff || row.unverified_handoff || row.duplicate_handoff || row.transfer_block ? '请先核对原手机和平台，避免重复发布' :
        row.inactive_trial ? '原试运营已结束或变更' :
        row.content_id ? '已进入稿件审核流程' : row.publication_url ? '人工登记发布' : '请先核对平台是否已发布，已有作品请直接登记'} ·{' '}
      {row.metric}
      {row.review_on && ' · 复盘 ' + row.review_on}
    </p>
  </>
}

export function TrialRecord({ row, change }: Props) {
  const [url, setUrl] = useState('')
  const [sample, setSample] = useState({ name: '', definition: '', unit: '', day: '', value: '', window_hours: '' })
  const [account, setAccount] = useState('')
  const [surface, setSurface] = useState('')
  const [time, setTime] = useState('')
  const bound = row.publication_account || (row.account === '人工发布' ? '' : row.account)

  const accountField = bound ? <p>发布账号 · {bound}</p> : (
    <label className="flex flex-col gap-1 text-sm">
      发布账号标识
      <Input maxLength={128} onChange={event => setAccount(event.target.value)} placeholder="填写稳定账号 ID，请勿填写密码" required value={account} />
    </label>
  )

  const attribution: Record<string, string> = bound ? {} : { account_id: account.trim() }

  return (
    <details className="space-y-2 border-t pt-2">
      <TrialSummary row={row} />
      {row.transfer_block ? <MigratedTrial state={row.transfer_block} /> :
        row.unverified_handoff ? <p role="status">无法核实交接时的原稿。请保留原记录并核对原手机和平台，勿重新发布。</p> :
        row.duplicate_handoff ? <PendingCopy original={row.duplicate_handoff} /> : !row.content_id &&
        row.trial_started &&
        (row.publication_url ? (
          <div className="space-y-2">
            {row.publication_day && <PublicationDate row={row} />}
            <p className="break-all text-sm">{row.publication_url}</p>
            {row.web_check ? <WebCheck check={row.web_check} /> : <p className="text-xs text-muted-foreground">
              尚未核对网页文字。若该站已学会读取正文，可在本主题搜索并打开这篇作品，预览后核对。
            </p>}
            {row.measurements?.map(m => (
              <p key={m.id}>
                {m.day} · {m.name} {m.value}
                {m.unit} · {m.definition} · {m.window_hours ? `观察 ${m.window_hours} 小时` : '观察时长未记录'}
                <SampleTime sample={m} />
              </p>
            ))}
            {row.restored_trial ? <p className="text-sm">迁移的试运营记录 · 仅供核对，未恢复平台授权或试运营计划。请在本主题重新验证网站的搜索和正文读取步骤。</p> :
              row.inactive_trial ? <p>保留原登记与指标，仅供核对。</p> : <form
              className="flex flex-wrap gap-2"
              onSubmit={e => {
                e.preventDefault()

                const observed: Record<string, string> = surface
                  ? { surface, observed_at: new Date(sample.day + 'T' + time).toISOString() }
                  : {}

                void change('measure', { ...sample, ...attribution, ...observed })
              }}
            >
              {accountField}
              {(
                [
                  ['day', '观察日期', 'date'],
                  ['window_hours', '观察时长（小时）', 'number'],
                  ['name', '指标名称', 'text'],
                  ['value', '数值', 'number'],
                  ['unit', '单位', 'text'],
                  ['definition', '统计口径', 'text']
                ] as const
              ).map(([key, label, type]) => (
                <label className="flex flex-col gap-1 text-sm" key={key}>
                  {label}
                  <Input
                    maxLength={200}
                    min={key === 'window_hours' ? 1 : key === 'day' ? row.publication_day : undefined}
                    onChange={e => setSample({ ...sample, [key]: e.target.value })}
                    required={key !== 'unit'}
                    step={key === 'window_hours' ? 1 : key === 'value' ? 'any' : undefined}
                    type={type}
                    value={sample[key]}
                  />
                </label>
              ))}
              <SampleFields setSurface={setSurface} setTime={setTime} surface={surface} time={time} />
              <Button className="self-end" type="submit">
                登记指标
              </Button>
            </form>}
          </div>
        ) : row.handoff ? (
          <>
            {row.handoff.reconcile_only && <OriginalOnly />}
            <TrialReport day={row.day} handoff={row.handoff} key={row.handoff.version} submit={fields => change('release', fields)} />
          </>
        ) : !row.inactive_trial && (row.reporting ? (
          <TrialPublication bound={bound} day={row.day} key={row.reporting.version} review={row.reporting}
            submit={fields => change('report', fields)} />
        ) : (
          <form
            className="flex flex-wrap gap-2"
            onSubmit={e => {
              e.preventDefault()
              void change('release', { url, ...attribution })
            }}
          >
            <p className="basis-full text-xs text-muted-foreground">当前服务按登记日记录，跨天补登请先更新服务。</p>
            {accountField}
            <Input
              aria-label="公开作品链接"
              maxLength={1200}
              onChange={e => setUrl(e.target.value)}
              placeholder="在平台发布后粘贴公开作品链接"
              required
              type="url"
              value={url}
            />
            <Button type="submit">登记已人工发布</Button>
          </form>
        )))}
    </details>
  )
}

function PublicationDate({ row }: Pick<Props, 'row'>) {
  if (row.after_handoff) { return <p>实际发布日期 · {row.publication_day}</p> }

  if (row.publication_timezone) {
    return <p>实际发布日期 · {row.publication_day}（{row.publication_timezone}）</p>
  }

  return <p>登记日期 · {row.publication_day}（未确认实际发布日期）</p>
}
