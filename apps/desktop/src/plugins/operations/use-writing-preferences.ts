import { host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import type { Creation, EditPair } from './creative-settings'
import type { EditDecision } from './edit-decisions'
import { type Adoption, adoptionFields, sceneWarning, trackAdoption } from './preference-adoption'
import { guardWorkspaceChange } from './workspace-navigation'
import { $workspaceDirty, ownerKey } from './workspace-state'
import type { OutcomeReport } from './writing-outcomes'

export const dimensions = { voice: '口吻', length: '篇幅', headline: '标题', visual: '配图' }
type Dimension = keyof typeof dimensions
export interface StyleValues extends Record<Dimension, string> {
  scene: string
  notes: string
  avoid: string
}
export interface StyleVersion {
  values: StyleValues
  time?: string
  revision: number
  reason: string
}
interface Suggestion {
  id: string
  evidence: string
  changes: Partial<StyleValues>
  sources?: string[]
}
export interface WritingArticle {
  id: string
  unavailable?: string
  title: string
  scene: string
  text_key: string
  revision: string
  structure_only: boolean
  length: number
}
export type Rating = 'like' | 'dislike' | 'reference'
export interface SavedScore {
  score: number
  tags: string[]
  note: string
}
export interface ScoreOption {
  keep: string
  change: string
  positive: string
  negative: string
}
interface ScoreStat {
  label: string
  count: number
}
interface Catalog {
  edit_decisions?: EditDecision[]
  outcomes?: OutcomeReport
  creation?: Creation
  preferred_source?: string
  suggest_peer?: boolean
  creative_edits?: EditPair[]
  score_options?: ScoreOption[]
  scores?: Record<string, SavedScore>
  score_summary?: { count: number; average: number | null; keep: ScoreStat[]; change: ScoreStat[]; sample_size: number }
  scenes: Record<string, string>
  articles: WritingArticle[]
  feedback: Record<string, { rating: Rating }>
  inherited: boolean
  can_share: boolean
  has_shared: boolean
  platform: string
  platforms: Record<string, string>
  topic: string
  account_hint: string
  plan_style: string
  audience: string
  stamp: string
  revision: number
  choices: Record<Dimension, string[]>
  values: StyleValues
  history: StyleVersion[]
  current_reason?: string
  suggestions: Suggestion[]
  active: boolean
}
interface Proposal {
  recommendation_stamp?: string
  values: StyleValues
  reason: string
  basis: Record<string, number>
}
interface Sample {
  title: string
  body: string
}

const path = '/writing-preferences'

const reloadHints: Record<string, string> = {
  undo_edit_decision: '撤销结果待核对，请重新加载查看改稿建议记录。',
  edit_focus: '改稿参考范围未确认，请重新加载核对。',
  outcome: '改稿参考范围未确认，请重新加载核对。'
}

function evidence(action: string, outcomes?: OutcomeReport, adoption?: Adoption) {
  // A later edit must not silently become the basis for accepting a
  // recommendation that was made when there were no usable samples.
  const fields = adoptionFields(action, adoption)

  return outcomes || action === 'suggest' || adoption ? { ...fields, outcome_stamp: outcomes?.stamp ?? null } : fields
}

function savedNotice(action: string, extra: Record<string, unknown>) {
  const confirmations: Record<string, string> = {
    creation: '已保存创作策略。请重新生成选题，已有稿件保持不变。',
    creative_reference: '已恢复自动选择，请重新生成选题。',
    ignore: '已忽略',
    undo_edit_decision: '已撤销这次改稿决定，原稿保持不变',
    edit_focus: '已更新改稿参考范围，已保存的偏好保持不变',
    outcome: extra.included ? '已恢复参考本篇改稿和采用记录' : '已暂停参考本篇改稿和采用记录',
    share: '已设为账号默认',
    unshare: '已取消账号默认',
    feedback: '已更新写法反馈',
    score: extra.score === null ? '已撤销评分，后续写稿不再参考' : '评分已保存，下一篇写稿时参考'
  }

  return confirmations[action] || '已保存，下一篇生效'
}

function message(error: unknown) {
  const text = String(error)

  return (
    text.match(/"detail"\s*:\s*"([^"]+)"/)?.[1] ||
    (/404/.test(text) ? '请更新并重启运营服务' : '操作未完成，请检查连接后重试')
  )
}

export function useWritingPreferences(ctx: PluginContext, article?: string, initialPlatform = 'xiaohongshu') {
  const owner = useValue(host.state.requestOwner)
  const [platform, setPlatform] = useState(initialPlatform)
  const [data, setData] = useState<Catalog & { signal: AbortSignal }>()
  const [values, setValues] = useState<StyleValues>()
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [reload, setReload] = useState(0)
  const [proposal, setProposal] = useState<Proposal>()
  const [adoption, setAdoption] = useState<Adoption>()
  const sceneConflict = Boolean(adoption && adoption.scene !== values?.scene)
  const [sample, setSample] = useState<Sample>()
  const [seed, setSeed] = useState('')
  const [creationDirty, setCreationDirty] = useState(false)

  const dirty = Boolean(
    values &&
    data &&
    Object.keys(values).some(k => values[k as keyof StyleValues] !== data.values[k as keyof StyleValues])
  )

  useEffect(() => {
    if (!dirty && !creationDirty) {
      return
    }

    const key = ownerKey(owner)
    const mark = 'writing:' + data?.stamp
    $workspaceDirty.set({ ...$workspaceDirty.get(), [key]: mark })

    return () => {
      if ($workspaceDirty.get()[key] === mark) {
        $workspaceDirty.set({ ...$workspaceDirty.get(), [key]: undefined })
      }
    }
  }, [owner, dirty, creationDirty, data?.stamp])

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    setBusy('')
    setData(undefined)
    setValues(undefined)
    setNotice('')
    setError('')
    setProposal(undefined)
    setAdoption(undefined)
    setSample(undefined)
    setSeed('')
    setCreationDirty(false)
    void ctx
      .rest<Catalog>(
        path + '?platform=' + encodeURIComponent(platform) + (article ? '&article=' + encodeURIComponent(article) : '')
      )
      .then(value => {
        if (!signal.aborted) {
          setData({ ...value, signal })
          setValues(value.values)
        }
      })
      .catch(reason => {
        if (!signal.aborted) {
          setError(message(reason))
        }
      })

    return () => {
      controller.abort()
    }
  }, [ctx, platform, reload, article])

  function edit(next: StyleValues, accepting = false) {
    if (!data || !values) { return }
    setAdoption(trackAdoption(adoption, data.values, values, next, accepting ? proposal : undefined))
    setValues(next)
    setSample(undefined)

    if (!accepting) {
      setProposal(undefined)
    }

    if (error === sceneWarning) { setError('') }
    setNotice('')
  }

  async function run(action: string, extra: Record<string, unknown> = {}) {
    if (!data || busy || !data.active) {
      return
    }

    if (sceneConflict) {
      setError(sceneWarning)

      return
    }

    const { signal } = data
    setBusy(action)
    setError('')
    setNotice('')

    const body = { stamp: data.stamp, platform, action, ...(article ? { single: true } : {}),
      ...evidence(action, data.outcomes, adoption), ...extra }

    try {
      if (action === 'suggest' || action === 'preview') {
        const opts = {
          method: 'POST' as const,
          body: { ...body, values, mode: action, seed: action === 'preview' ? seed : '' },
          timeoutMs: 380000
        }

        if (action === 'preview') {
          const next = await ctx.rest<Sample>(path + '/generate', opts)

          if (!signal.aborted) {
            setSample(next)
          }
        } else {
          const next = await ctx.rest<Proposal>(path + '/generate', opts)

          if (signal.aborted) {
            return
          }

          setProposal(next)
        }

        return
      }

      const saved = await ctx.rest<Catalog>(path, {
        method: 'PUT',
        body: { ...body, ...(action === 'save' ? { values } : {}) }
      })

      if (signal.aborted) {
        return
      }

      setData({ ...saved, signal })
      setValues(saved.values)
      setSample(undefined)
      setProposal(undefined)
      setAdoption(undefined)
      setNotice(savedNotice(action, extra))
    } catch (reason) {
      if (!signal.aborted) {
        const hint = reloadHints[action] || ''

        if (adoption || hint) {
          setProposal(undefined)
          setSample(undefined)
        }

        setError(hint + message(reason))
      }
    } finally {
      if (!signal.aborted) {
        setBusy('')
      }
    }
  }

  return {
    data,
    score: (item: WritingArticle, value: SavedScore | null) =>
      run('score', {
        article: item.id,
        text_key: item.text_key,
        content_revision: item.revision,
        ...(value ?? { score: null })
      }),
    rate: (item: WritingArticle, rating: Rating) =>
      run('feedback', {
        article: item.id,
        text_key: item.text_key,
        rating: data?.feedback[item.id]?.rating === rating ? 'remove' : rating
      }),
    values,
    busy,
    error,
    notice,
    proposal,
    adoption,
    sceneConflict,
    sample,
    seed,
    dirty,
    creationDirty,
    setCreationDirty,
    edit,
    run,
    retry: () => guardWorkspaceChange(owner, () => setReload(n => n + 1)),
    select: (next: string) => guardWorkspaceChange(owner, () => setPlatform(next)),
    type: (text: string) => {
      setSeed(text)
      setSample(undefined)
    }
  }
}
