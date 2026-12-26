import type { BrowserExecution } from './browser-execution'
import { READINESS_MS } from './browser-timeouts'
import { BrowserReadinessError, waitForRead } from './browser-wait'
import type { BrowserCommand } from './types'

export function commentMode({ kind, payload }: BrowserCommand) {
  return {
    readingNote: kind === 'inbox' && payload.kind === 'comment' && payload.read_comment === true,
    sameNote: kind === 'interact' && payload.kind === 'comment' && !!payload.comment_context
  }
}

interface Operations {
  navigate: (url: string) => Promise<void>
  page: (operation: string) => Promise<any>
  ready: (phase: string) => Promise<unknown>
  clickLabel: (label: string) => Promise<unknown>
  locations: Record<string, string>
}

async function messages(operations: Operations) {
  const entry = await operations.page('open-messages')

  if (!entry.opened) { throw new BrowserReadinessError(entry.reason, 'CAPABILITY_UNAVAILABLE') }
}

export async function openInventory(payload: Record<string, any>, operations: Operations) {
  if (payload.kind === 'dm') { await messages(operations) } else { await operations.navigate(operations.locations[payload.kind]) }

  if (payload.kind === 'follow') { await operations.clickLabel('粉丝') }
  await operations.ready('inventory')
}

export async function openInteraction(payload: Record<string, any>, operations: Operations) {
  if (payload.kind === 'comment') {
    const url = payload.inventory_url ? new URL(payload.inventory_url) : null
    await operations.navigate(url?.hostname === 'www.xiaohongshu.com' && url.pathname === '/search_result' ? url.href : operations.locations.comment)
    await operations.ready('inventory')
    const opened = await operations.page('open-note')

    if (opened.opened !== payload.target) { throw new BrowserReadinessError(opened.reason, 'PAGE_NOT_READY') }
  } else if (payload.kind === 'dm') { await messages(operations) } else {
    await operations.navigate(operations.locations[payload.kind])

    if (payload.kind === 'follow') { await operations.clickLabel('粉丝') }
  }
}

export async function readCommentNote(payload: Record<string, any>, operations: Operations,
  execution: BrowserExecution, sleep?: (ms: number) => Promise<unknown>) {
  await openInteraction(payload, operations)
  let previous = ''

  // The URL may change before the detail overlay has finished rendering.
  return waitForRead(() => operations.page('comment-detail'), result => {
    const current = result.ready ? JSON.stringify(result) : ''
    const stable = !!current && current === previous
    previous = current

    return stable
  }, READINESS_MS, false, sleep, execution)
}

interface InteractionObservation {
  state: string
  note_id?: string
  account_id?: string
  comment_id?: string
  preexisting_comment?: unknown
}

// A stable old ID is a completed observation with an unresolved outcome.
// Polling again could turn the same row without its number into a false success.
export function observedInteraction(result: InteractionObservation) {
  return result.state === 'confirmed' || (result.state === 'unknown' && !!result.preexisting_comment)
}

export async function verifyInteraction(payload: Record<string, any>, operations: Operations,
  execution: BrowserExecution, sleep?: (ms: number) => Promise<unknown>) {
  if (payload.kind === 'comment' && payload.comment_baseline?.target === payload.target &&
      Array.isArray(payload.comment_baseline?.ids)) {
    await openInteraction(payload, operations)

    const observation = await waitForRead(() => operations.page('interaction-result'),
      observedInteraction, READINESS_MS, true, sleep, execution)

    if (observation.state !== 'confirmed' || payload.comment_baseline.after_submit) { return observation }

    const { note_id, account_id, comment_id } = observation

    // A lost permit response may mean the original window never clicked.
    if (!comment_id) { return { state: 'unknown', evidence: '未记录到发送后的核对步骤，请人工核对原帖' } }

    return { state: 'unknown', evidence: '发现同文评论，尚不能确认发送时间',
      comment_candidate: { note_id, account_id, comment_id } }
  }

  if (payload.kind === 'dm') {
    await openInteraction(payload, operations)
    await operations.ready('interaction')

    return operations.page('verify-direct-reply')
  }

  if (payload.kind === 'follow') {
    await operations.navigate(operations.locations.follow)
    await operations.clickLabel('粉丝')

    return await operations.page('interaction-result')
  }

  return { state: 'unknown', evidence: '没有可可靠核对的外部链接或消息回执，请人工核对' }
}
