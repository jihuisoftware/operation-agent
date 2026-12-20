import type { BrowserExecution } from './browser-execution'
import { READINESS_MS } from './browser-timeouts'
import { BrowserReadinessError, waitForRead } from './browser-wait'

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

export async function verifyInteraction(payload: Record<string, any>, operations: Operations,
  execution: BrowserExecution, sleep?: (ms: number) => Promise<unknown>) {
  if (payload.kind === 'comment' && payload.comment_baseline?.target === payload.target &&
      Array.isArray(payload.comment_baseline?.ids)) {
    await openInteraction(payload, operations)

    const observation = await waitForRead(() => operations.page('interaction-result'),
      result => result.state === 'confirmed', READINESS_MS, true, sleep, execution)

    if (observation.state !== 'confirmed') {
      return { state: 'unknown', evidence: '未核对到唯一评论，请人工核对原帖' }
    }

    const { note_id, account_id, comment_id } = observation

    // Reloading can reveal old comments that were outside the original list.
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
