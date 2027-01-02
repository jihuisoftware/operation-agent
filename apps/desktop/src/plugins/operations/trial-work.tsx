import { Button, formatTimestampMinute, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { Experience } from './experience-entry'
import { type Application, applicationStates, TrialApplication } from './trial-application'

const workStates = {
  ...applicationStates,
  unpublished: '作品尚未登记，请到「素材库 → 平台研究」核对',
  unavailable: '试稿与原试验的关联无法核对',
  disputed: '登记信息有差异，已暂停效果比较'
}

export interface TrialWorkSummary {
  state: keyof typeof workStates
  version?: string
}

interface Publication {
  id: string
  revision: number
  day: string
  title: string
  publication_day: string
  publication_account: string
  publication_url: string
  application: Application
  history: { state: Application['state']; at: string }[]
}

export type ChangeApplication = (work: Pick<Publication, 'id' | 'revision'>,
  fields: Record<string, string>) => Promise<void>

interface Props {
  row: Experience
  ctx: PluginContext
  dirty: boolean
  change?: ChangeApplication
}

export function TrialWork({ row, ctx, dirty, change }: Props) {
  const [work, setWork] = useState<Publication>()
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const summary = row.trial_work

  if (!summary) {return null}

  const label = '公开作品 · ' + workStates[summary.state]

  if (!summary.version) {return <p className="text-sm text-muted-foreground">{label}</p>}

  const load = async () => {
    if (loading || work) {return}
    setLoading(true)
    setError('')

    try {
      const query = new URLSearchParams({ revision: String(row.revision), version: summary.version || '' })
      const data = await ctx.rest<Publication>('/operator/experiences/' + encodeURIComponent(row.id) + '/trial?' + query)

      setWork(data)
    } catch (reason) {
      setError(String(reason))
    } finally {
      setLoading(false)
    }
  }

  return <details className="space-y-2 text-sm" onToggle={event => {
    if (event.currentTarget.open) {void load()}
  }}>
    <summary className="cursor-pointer">{label} · 查看作品与采用记录</summary>
    {loading && <p role="status">正在核对原作品…</p>}
    {error && <p role="alert">{error} <Button onClick={() => void load()} variant="link">重试</Button></p>}
    {work && <>
      <p className="font-medium">{work.title}</p>
      <p>试稿于 {work.day} · 发布于 {work.publication_day} · 账号 {work.publication_account}</p>
      <p className="break-all text-muted-foreground">{work.publication_url}</p>
      {change && <fieldset disabled={dirty}>
        <TrialApplication change={(_, fields) => change(work, fields)} review={work.application} />
      </fieldset>}
      {work.history.length > 0 && <ol aria-label="最近的采用记录" className="space-y-1 text-xs text-muted-foreground">
        {work.history.map((event, index) => <li key={index}>
          {formatTimestampMinute(event.at)} · {applicationStates[event.state]}
        </li>)}
      </ol>}
    </>}
  </details>
}
