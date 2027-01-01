import type { PluginContext } from '@hermes/plugin-sdk'
import { atom } from 'nanostores'

import { type ConflictReview, keepCopy, reviewedDraft } from './conflict'
import { rejectedCover } from './designer-save'
import { firstCopy, journal, type OpenedRecovery, type Pending, type Recovery } from './journal'
import { reviewNavigation } from './review-navigation'
import { base, type Draft, type Fields, fields, hasDraftContent, type SubmissionTarget } from './types'
interface State extends Recovery {
  status: string
  conflict: boolean
  error: string
}

export function writer(ctx: PluginContext, key: string, initial: OpenedRecovery) {
  let resumedFrom = initial.resumedFrom

  const state = atom<State>({
    draft: initial.draft,
    dirty: initial.dirty,
    pending: initial.pending,
    status: initial.dirty && !initial.pending && !initial.draft.revision && !initial.draft.origin.content_id
      ? '本机暂存 · 请保存草稿'
      : initial.dirty ? '有本机恢复内容，等待同步'
      : initial.draft.last_submission?.revision === initial.draft.revision ? '已提交审核'
      : initial.draft.revision ? '已保存' : initial.draft.origin.content_id ? '尚未修改' : '未保存',
    conflict: false,
    error: ''
  })

  let timer: ReturnType<typeof setTimeout> | undefined,
    saving: Promise<void> | undefined,
    disposed = false,
    composing = false

  let writes = Promise.resolve(),
    retries = 0

  let replaceImages: ((ids: string[]) => void) | undefined
  const patch = (value: Partial<State>) => state.set({ ...state.get(), ...value })

  const persist = () => {
    const { draft, dirty, pending } = state.get()
    writes = writes
      .catch(() => undefined)
      .then(async () => {
        await journal(key, { draft, dirty, pending }, resumedFrom)
        resumedFrom = undefined
      })

    return writes.catch(reason => {
      patch({ error: `本机恢复副本不可用，请确认后台保存成功后再离开：${String(reason)}` })
      throw reason
    })
  }

  const prepare = async () => {
    const { draft } = state.get()

    if (!draft.revision && draft.origin.content_id) {patch({ dirty: true })}
    await save()
  }

  const attempt = async () => {
    while (state.get().dirty || state.get().pending) {
      if (state.get().conflict) {
        throw new Error('409 版本冲突，请另存副本或载入服务器版本')
      }

      if (composing) {
        return
      }

      const current = state.get()

      if (!current.pending && !hasDraftContent(current.draft)) {return}

      const pending: Pending = current.pending || {
        fields: fields(current.draft),
        expected_revision: current.draft.revision,
        request_id: crypto.randomUUID()
      }

      patch({ pending, status: '正在保存…', error: '' })
      await persist().catch(() => undefined)

      try {
        const ack = await savePending(ctx, current.draft, pending)

        const latest = state.get().draft
        const dirty = JSON.stringify(fields(latest)) !== JSON.stringify(pending.fields)
        retries = 0
        patch({
          draft: {
            ...latest,
            revision: ack.revision!,
            updated: ack.updated!,
            policy_version: ack.policy_version ?? latest.policy_version
          },
          pending: undefined,
          dirty,
          status: dirty ? '等待保存' : '已保存'
        })
        await persist().catch(() => undefined)
      } catch (reason) {
        const error = String(reason),
          conflict = /409/.test(error)

        patch({
          status: conflict ? '版本冲突，已保留本机内容' : '仅本机暂存 · 点击保存重试',
          conflict,
          error,
          ...(!conflict && /40[023]|413|422/.test(error) ? { pending: undefined, ...rejectedCover(pending, state.get().draft) } : {})
        })
        await persist().catch(() => undefined)
        throw reason
      }
    }
  }

  const save = () => {
    clearTimeout(timer)

    if (!saving) {
      saving = attempt()
        .catch(reason => {
          if (!disposed && !/40[0-9]|413|422/.test(String(reason)) && retries < 3) {
            timer = setTimeout(() => {
              void save().catch(() => undefined)
            }, [5000, 15000, 30000][retries++])
          }

          throw reason
        })
        .finally(() => {
          saving = undefined
        })
    }

    return saving
  }

  const schedule = () => {
    clearTimeout(timer)

    if (!disposed && !composing && (state.get().draft.revision > 0 || state.get().draft.origin.content_id)) {
      timer = setTimeout(() => {
        void save().catch(() => undefined)
      }, 2000)
    }
  }

  async function resolve(review: ConflictReview, keep: boolean) {
    if (saving) {await saving.catch(() => undefined)}

    const current = () => {
      const value = state.get()

      if (disposed || !value.conflict || value.draft !== review.local || !value.pending) {
        throw new Error('本机草稿已变化，请重新对照两版')
      }

      return value.pending
    }

    current()
    let draft = await reviewedDraft(ctx, review)
    const pending = current()
    const id = keep ? await keepCopy(ctx, review, pending.request_id, current) : undefined

    if (id) {draft = await reviewedDraft(ctx, review)}

    const clean = { draft, dirty: false, pending: undefined }

    // Serialize with autosave. A failed local commit must leave the recoverable
    // draft on screen, and typing during this write queues a newer checkpoint.
    writes = writes.catch(() => undefined).then(async () => {
      current()
      await journal(key, clean, resumedFrom)
      resumedFrom = undefined
      current()
      clearTimeout(timer)
      patch({ ...clean, conflict: false, error: '', status: '已重新载入' })
    })
    await writes

    return { id: id ?? draft.id }
  }

  return {
    navigation: reviewNavigation(),
    state,
    save,
    prepare,
    checkpoint: persist,
    async flush() {
      composing = false

      try {
        await save()
      } catch {
        // An offline or conflicted draft can safely leave once IndexedDB commits it.
        await persist()
      }
    },
    async applyDesignerCover(assetId: string, jobId: string) {
      const current = state.get()
      const draft = { ...current.draft, cover_asset_id: assetId }
      patch({
        draft,
        dirty: true,
        pending: {
          fields: fields(draft),
          expected_revision: draft.revision,
          request_id: crypto.randomUUID(),
          designer_job_id: jobId,
          previous_cover: current.draft.cover_asset_id
        }
      })
      await save()
    },
    bindImages(handler: (ids: string[]) => void) {
      replaceImages = handler

      return () => {
        if (replaceImages === handler) {
          replaceImages = undefined
        }
      }
    },
    applyImages(ids: string[]) {
      if (!replaceImages) {
        throw new Error('编辑器尚未就绪')
      }

      replaceImages(ids)
    },
    edit(value: Partial<Fields>) {
      const draft = { ...state.get().draft, ...value }
      const meaningful = hasDraftContent(draft)
      patch({
        draft,
        dirty: Boolean(draft.revision || meaningful || state.get().pending),
        status: draft.revision && meaningful ? '等待保存' : '未保存'
      })
      void persist().catch(() => undefined)
      schedule()
    },
    composition(active: boolean) {
      composing = active

      if (!active) {
        schedule()
      }
    },
    async compare(): Promise<ConflictReview> {
      const { draft: local } = state.get()
      const remote = await ctx.rest<Draft>(`${base}/${local.id}`)

      if (!state.get().conflict || state.get().draft !== local || remote.id !== local.id) {
        throw new Error('草稿已变化，请重新对照两版')
      }

      return { local, remote }
    },
    async reload(review: ConflictReview) {
      await resolve(review, false)
    },
    async submit(mode?: 'new' | 'update', confirmedRevision?: string, confirmedFeedback?: string) {
      await prepare()
      const current = state.get()
      const { draft } = current

      if (current.dirty || current.conflict || current.pending || !draft.revision) {
        throw new Error('请先完成保存并处理冲突')
      }

      const detail = await ctx.rest<Draft>(`${base}/${draft.id}?review_changes=true`)
      const target = detail.submission_target

      if (detail.revision !== draft.revision || state.get().draft !== draft) {
        throw new Error('草稿已变化，请核对后重新提交')
      }

      if (!target && draft.origin.content_id) {
        throw new Error('请更新后端后再提交编辑草稿')
      }

      if (target && mode !== 'new' && needsConfirmation(target, mode, confirmedRevision, confirmedFeedback)) {
        return { choice: target }
      }

      const result = await ctx.rest<{ content_id: string; content_revision: string }>(`${base}/${draft.id}/submit`, {
        method: 'POST',
        body: {
          expected_revision: draft.revision,
          version: detail.policy_version,
          request_id: crypto.randomUUID(),
          mode,
          ...(mode === 'update' && confirmedFeedback ? { feedback_version: confirmedFeedback } : {}),
          target_revision: confirmedRevision
        }
      })

      const latest = state.get()
      patch({
        draft: {
          ...latest.draft,
          origin: { ...draft.origin, content_id: result.content_id, content_revision: result.content_revision },
          last_submission: { content_id: result.content_id, revision: draft.revision },
          submission_target: { state: 'current', revision: result.content_revision }
        },
        status: latest.dirty ? latest.status : '已提交审核'
      })
      await persist().catch(() => undefined)

      return { content_id: result.content_id }
    },
    async copy(review?: ConflictReview) {
      if (review) {return resolve(review, true)}

      const current = state.get()

      if (current.conflict) {throw new Error('请先对照两版草稿')}

      if (!current.draft.revision) {await prepare()}

      return ctx.rest<{ id: string }>(base, {
        method: 'POST',
        body: { copy_from: current.draft.id, local: fields(current.draft), request_id: crypto.randomUUID() }
      })
    },
    retireOffline() {
      // A first save can be awaiting a receipt. Never discard that request mid-flight.
      if (saving || !firstCopy(state.get()))
        {throw new Error('草稿正在保存或已经同步，请刷新后再删除')}

      clearTimeout(timer)
      disposed = true

      return writes
    },
    dispose() {
      disposed = true
      clearTimeout(timer)

      if (state.get().draft.revision || state.get().dirty) {void persist().catch(() => undefined)}
    }
  }
}

export type Writer = ReturnType<typeof writer>

function needsConfirmation(target: SubmissionTarget, mode?: 'update', revision?: string, feedback?: string) {
  if (target.state === 'missing') { return true }

  if (mode !== 'update') { return target.state === 'changed' || !!target.feedback }

  return !revision || target.revision !== revision || target.feedback?.version !== feedback
}

function savePending(ctx: PluginContext, draft: Draft, pending: Pending) {
  const { id, origin } = draft

  if (pending.expected_revision === 0) {
    return ctx.rest<Partial<Draft>>(base, {
      method: 'POST',
      body: { id, request_id: pending.request_id, first_save: pending.fields,
        ...(origin.content_id ? { from_content: origin.content_id, from_revision: origin.content_revision } : {}) }
    })
  }

  return ctx.rest<Partial<Draft>>(`${base}/${id}`, {
    method: 'PUT',
    body: {
      ...pending.fields,
      expected_revision: pending.expected_revision,
      request_id: pending.request_id,
      designer_job_id: pending.designer_job_id
    }
  })
}
