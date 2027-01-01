import type { PluginContext } from '@hermes/plugin-sdk'

import { base, type Draft, fields } from './types'

export interface ConflictReview {
  local: Draft
  remote: Draft
}

// SQLite and the editor can serialize node attributes in different orders.
export function canonical(value: unknown) {
  return JSON.stringify(value, (_key, item) => {
    if (!item || typeof item !== 'object' || Array.isArray(item)) {return item}

    return Object.fromEntries(Object.keys(item).sort().map(key => [key, item[key]]))
  })
}

function snapshot(draft: Draft) {
  return canonical([draft.id, draft.revision, draft.archived, draft.origin, draft.last_submission, fields(draft)])
}

export async function reviewedDraft(ctx: PluginContext, { local, remote }: ConflictReview) {
  const latest = await ctx.rest<Draft>(`${base}/${local.id}`)

  if (latest.id !== local.id || latest.copy_guard !== remote.copy_guard || snapshot(latest) !== snapshot(remote)) {
    throw new Error('后台草稿已变化，请重新对照两版')
  }

  return latest
}

async function copyKey(draft: Draft, request: string) {
  const input = new TextEncoder().encode(canonical([draft.id, request, fields(draft)]))
  const digest = await crypto.subtle.digest('SHA-256', input)

  return 'copy-' + Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('')
}

export async function keepCopy(ctx: PluginContext, review: ConflictReview, request: string, check: () => void) {
  const { local, remote } = review
  const id = await copyKey(local, request)

  check()

  // A first-save ID collision must not adopt the unrelated server draft's provenance.
  const input = local.revision ? { copy_from: local.id, local: fields(local), copy_guard: remote.copy_guard }
    : { first_save: fields(local), from_content: local.origin.content_id, from_revision: local.origin.content_revision }

  try {
    const result = await ctx.rest<{ id: string }>(base, {
      method: 'POST',
      body: { id, request_id: id, ...input }
    })

    if (result.id !== id) {throw new Error('无法核对副本编号，已保留本机修改')}
  } catch (error) {
    // A prior copy may have committed before a lost response and a later change
    // to the reviewed guard. Only a matching, independently readable copy counts.
    if (!/\b409\b/.test(String(error))) {throw error}
  }

  const copy = await ctx.rest<Draft>(`${base}/${id}`)

  const wrongSource = local.revision ? copy.copied_from !== local.id :
    copy.origin.kind !== local.origin.kind || copy.origin.content_id !== local.origin.content_id

  if (copy.id !== id || copy.archived || wrongSource || canonical(fields(copy)) !== canonical(fields(local))) {
    throw new Error('副本已变化，已保留本机修改，请在草稿列表核对')
  }

  return copy.id
}
