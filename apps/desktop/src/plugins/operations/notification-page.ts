import type { BrowserExecution } from './browser-execution'
import { READINESS_MS } from './browser-timeouts'
import { BrowserReadinessError, waitForRead } from './browser-wait'

// Runs inside the signed-in notification page. Read only the selected tab's loaded rows.
export function notificationPage(source: string, select: boolean, readRow = readNotificationRow) {
  const titles: Record<string, string> = { reply: '评论和@', reaction: '赞和收藏', follow: '新增关注' }
  if (location.origin !== 'https://www.xiaohongshu.com' || location.pathname !== '/notification' || !titles[source]) {
    throw new Error('通知页地址或来源不匹配')
  }
  const tabs = [...document.querySelectorAll<HTMLElement>('.reds-tabs-list .reds-tab-item')].filter(tab =>
    [...tab.querySelectorAll('span')].some(label => label.textContent?.replace(/\s/g, '') === titles[source]))
  const tab = tabs.length === 1 ? tabs[0] : null

  const label = `小红书「${titles[source]}」`
  if (!tab) { return { ready: false, items: [], reason: `${label}页签无法唯一识别` } }
  if (!tab.classList.contains('active')) {
    if (select) { tab.click() }

    return { ready: false, items: [], inactive: true, reason: `${label}页签未能切换，请在运营画面检查通知页后重试` }
  }

  const panel = document.querySelector('.tabs-content-container')
  if (!panel || panel.querySelector('.loading-container')) {
    return { ready: false, items: [], reason: `${label}通知列表加载超时` }
  }
  const rows = [...panel.querySelectorAll<HTMLElement>('.container')]
  const items = rows.map(row => readRow(row, source)).filter(item => item !== null)
  const empty = !rows.length && /^(暂无|还没有|没有收到|暂时没有)/.test(panel.textContent?.trim() || '')

  if (!items.length && !empty) {
    return { ready: false, items: [], reason: `${label}已选中，但未识别到对应通知或空列表提示` }
  }

  return { ready: true, items }
}

export async function waitForNotifications(
  source: string,
  run: (script: string) => Promise<ReturnType<typeof notificationPage>>,
  execution: BrowserExecution,
  sleep?: (ms: number) => Promise<unknown>,
  timeoutMs = READINESS_MS
) {
  const delays = [2000, 4000, 8000]
  let attempts = 0
  let nextAttempt = 0
  const read = async () => {
    const select = attempts < delays.length && execution.workNow() >= nextAttempt
    const result = await run(`(${notificationPage.toString()})(${JSON.stringify(source)},${select},(${readNotificationRow.toString()}))`)

    if (result.inactive && select) {
      nextAttempt = execution.workNow() + delays[attempts]
      attempts += 1
    }
    return result
  }
  const result = await waitForRead(
    read,
    value => value.ready || Boolean(value.inactive && attempts === delays.length && execution.workNow() >= nextAttempt),
    timeoutMs, true, sleep, execution
  )

  if (!result.ready) { throw new BrowserReadinessError(result.reason || '小红书通知页未就绪') }
  return result.items
}

export function readNotificationRow(row: HTMLElement, source: string) {
  const sender = row.querySelector<HTMLAnchorElement>('.user-info a[href*="/user/profile/"]')
  const hint = row.querySelector('.interaction-hint span:not(.interaction-time)')?.textContent?.trim() || ''
  const content = row.querySelector('.interaction-content')?.textContent?.trim() || ''
  const actor = sender && new URL(sender.getAttribute('href')!, location.href)
  if (!actor || actor.origin !== location.origin || !hint) { return null }
  // Ignore old rows while the platform switches tabs. Relative times and signed URLs are unstable IDs.
  const rowSource = /^(?:赞|点赞|收藏)/.test(hint) ? 'reaction' : /^(?:开始关注|关注了你)/.test(hint) ? 'follow' :
    /评论|回复|提及|@/.test(hint) ? 'reply' : ''
  if (rowSource !== source) { return null }
  const user = actor.pathname.match(/^\/user\/profile\/([^/]+)\/?$/)?.[1]
  if (!user) { return null }
  const note = row.getAttribute('note-id') || ''
  const quote = row.querySelector('.quote-info')?.textContent?.trim() || ''
  const id = source === 'follow' ? user : row.dataset.commentId || row.dataset.notificationId ||
    JSON.stringify([user, note, hint, content, quote])
  const time = row.querySelector('.interaction-time')
  return { id, content, note_id: note, sender_id: user, time_label: time?.textContent?.trim(), time_absolute: time?.getAttribute('datetime') || time?.getAttribute('title'),
    text: [sender?.textContent?.trim(), hint, content, quote].filter(Boolean).join(' · ').slice(0, 2000),
    url: actor.origin + actor.pathname, follows_me: source === 'follow',
    already_following: source === 'follow' && /^(互相关注|已关注)$/.test(row.querySelector('.follow-button')?.textContent?.trim() || '') }
}
