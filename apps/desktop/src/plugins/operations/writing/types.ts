import type { JSONContent } from '@tiptap/core'
export interface Fields {
  title: string
  document: JSONContent
  document_version: number
  source_ids: string[]
  original: boolean
  cover_asset_id: string
}
export interface SubmissionTarget {
  state: 'new' | 'current' | 'changed' | 'missing'
  revision?: string
  title?: string
  feedback?: {
    version: string
    items: { line: number; reason: string; original: string }[]
  }
}
export interface Draft extends Fields {
  id: string
  revision: number
  updated: string
  archived: boolean
  origin: { kind: string; content_id?: string; content_revision?: string }
  policy_version: number
  last_submission?: { content_id: string; revision?: number }
  submission_target?: SubmissionTarget
  copied_from?: string
  copy_guard?: string
  folder_revision?: boolean
}
export interface Preview {
  body: string
  asset_ids: string[]
  pending_images: string[]
  issues: string[]
  warnings: string[]
  automatic_cover: boolean
}
export const base = '/content/writing-drafts'

export function fields(draft: Fields): Fields {
  const { title, document, document_version, source_ids, original, cover_asset_id } = draft

  return { title, document, document_version, source_ids, original, cover_asset_id }
}

export function blankDraft(id: string): Draft {
  return {id, title: '', document: {type:'doc', content:[{type:'paragraph'}]}, document_version:1,
    source_ids:[], original:false, cover_asset_id:'', revision:0, updated:'', archived:false,
    origin:{kind:'original'}, policy_version:0}
}

function nodeHasContent(node: JSONContent): boolean {
  if (node.type === 'image' && node.attrs?.assetId) {return true}

  return Boolean(node.text?.trim() || node.content?.some(nodeHasContent))
}

export function hasDraftContent(draft: Fields): boolean {
  return Boolean(draft.title.trim() || draft.cover_asset_id || nodeHasContent(draft.document))
}
