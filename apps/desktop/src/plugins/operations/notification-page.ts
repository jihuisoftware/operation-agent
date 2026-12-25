import type { BrowserExecution } from './browser-execution'
import { READINESS_MS } from './browser-timeouts'
import { BrowserReadinessError, waitForRead } from './browser-wait'
import { readNotificationRow } from './notification-row'

// Runs inside the signed-in notification page. Read only the selected tab's loaded rows.
export function notificationPage(source: string, select: boolean, readRow = readNotificationRow, learned = '') {
  const titles: Record<string, string> = { reply: '评论和@', reaction: '赞和收藏', follow: '新增关注' }

  if (location.origin !== 'https://www.xiaohongshu.com' || location.pathname !== '/notification' || !titles[source]) {
    throw new Error('通知页地址或来源不匹配')
  }

  const tabs = [...document.querySelectorAll<HTMLElement>('.reds-tabs-list .reds-tab-item')].filter(tab =>
    [...tab.querySelectorAll('span')].some(label => label.textContent?.replace(/\s/g, '') === titles[source]))

  const recovered = learned
    ? [
        ...document.querySelectorAll<HTMLElement>('[role="tablist"] [role="tab"],.reds-tabs-list .reds-tab-item')
      ].filter(
        n =>
          !n.closest('article,form,[hidden],[aria-hidden=true]') &&
          n.getClientRects().length &&
          (n.getAttribute('aria-label') || n.title || n.textContent || '')
            .replace(/[\s\u200b]/g, '')
            .replace(/[（(]?\d+\+?[）)]?$/, '') === learned
      )
    : []

  const tab = tabs.length === 1 ? tabs[0] : recovered.length === 1 ? recovered[0] : null

  const label = `小红书「${titles[source]}」`

  if (!tab) { return { ready: false, items: [], reason: `${label}页签无法唯一识别` } }

  if (!tab.classList.contains('active') && !(learned&&tab.getAttribute('aria-selected')==='true')) {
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
  timeoutMs = READINESS_MS,
  recovery?: { identity: string; check: () => Promise<void> }
) {
  const delays = [2000, 4000, 8000]
  let attempts = 0
  let nextAttempt = 0
  let missing = 0

  const read = async () => {
    const alias = execution.strategy?.alias(source)
    const select = !alias && attempts < delays.length && execution.workNow() >= nextAttempt

    const result = await run(
      `(${notificationPage.toString()})(${JSON.stringify(source)},${select},(${readNotificationRow.toString()}),${JSON.stringify(alias || '')})`
    )

    if (
      recovery &&
      execution.strategy &&
      !result.ready &&
      result.reason?.includes('页签无法唯一识别') &&
      ++missing === 4
    ) {
      await execution.strategy.recover(source, 'tabs', recovery.identity, recovery.check)
    }

    if (result.inactive && select) {
      nextAttempt = execution.workNow() + delays[attempts]
      attempts += 1
    }

    return result
  }

  const result = await waitForRead(
    read,
    value => value.ready || Boolean(value.inactive && attempts === delays.length && execution.workNow() >= nextAttempt),
    timeoutMs,
    true,
    sleep,
    execution,
    `notifications-${source}`
  )

  if (recovery && execution.strategy?.alias(source)) {
    await recovery.check()
    await execution.strategy.verify(source, result.ready)
  }

  if (!result.ready) {
    throw new BrowserReadinessError(result.reason || '小红书通知页未就绪')
  }

  return result.items
}
