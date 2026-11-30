import type { BrowserExecution } from './browser-execution'
import { navigateGuest } from './browser-navigation'
import { SCRIPT_MS, READINESS_MS } from './browser-timeouts'
import { waitForRead } from './browser-wait'
import { inspectLoginPage } from './login-page'
import { notificationPage, readNotificationRow } from './notification-page'
import { reviewedRow, type ReviewAction, type ReviewPhase, type ReviewTarget } from './reviewed-notification-page'
import type { Api, BrowserCommand, Guest } from './types'
import { zhihuAccount, zhihuSources, zhihuTab } from './zhihu-notifications'

export async function executeReviewed(
  command: BrowserCommand,
  guest: Guest,
  api: Api,
  worker: string,
  execution: BrowserExecution,
  sleep: (ms: number) => Promise<unknown>
) {
  const payload = command.payload
  const verified: Partial<Record<ReviewAction, string>> = { ...payload.previously_verified }
  const check = async (submitting = false) => {
    execution.assert()
    await api('/worker/message-review-check', { command_id: command.id, worker, submitting })
    execution.assert()
  }
  const run = <T>(code: string): Promise<T> =>
    execution.wait(() => guest.executeJavaScript(code), SCRIPT_MS, true, '核对原通知')
  const wait = (read: () => Promise<boolean>) => waitForRead(read, Boolean, READINESS_MS, false, sleep, execution)
  try {
    await check()
    const zhihu = payload.platform === 'zhihu'
    const url = zhihu ? 'https://www.zhihu.com/notifications' : 'https://www.xiaohongshu.com/notification'
    await navigateGuest(guest, url, sleep, execution, true)
    const identity = zhihu
      ? '(() => (' + zhihuAccount.toString() + ')(false))'
      : '(() => (' + inspectLoginPage.toString() + ')("xiaohongshu").account_id)'
    if (zhihu) await run('(' + zhihuAccount.toString() + ')(true)')
    await wait(async () => (await run<string>(identity + '()')) === payload.account_id)
    const source = payload.source as 'reply' | 'follow'
    await wait(() =>
      zhihu
        ? run('(' + zhihuTab.toString() + ')(' + JSON.stringify(zhihuSources[source]) + ',true)')
        : run(
            '(' +
              notificationPage.toString() +
              ')(' +
              JSON.stringify(source) +
              ',true,(' +
              readNotificationRow.toString() +
              ')).ready'
          )
    )
    const target: ReviewTarget = {
      platform: payload.platform,
      account: payload.account_id,
      target: payload.target,
      key: payload.item.notification_key,
      reply: payload.proposal.reply,
      source
    }
    const step = (action: ReviewAction, phase: ReviewPhase) =>
      run<boolean>(
        '(' +
          reviewedRow.toString() +
          ')(' +
          [
            JSON.stringify(target),
            JSON.stringify(action),
            JSON.stringify(phase),
            '(' + readNotificationRow.toString() + ')',
            identity
          ].join(',') +
          ')'
      )
    for (const action of payload.proposal.actions as ReviewAction[]) {
      await check()
      if (payload.verify_only && verified[action]) continue
      if (!(await step(action, 'observe')) && !payload.verify_only) {
        if (action === 'reply') await step(action, 'prepare')
        await check(true)
        await execution.submission()
        const acknowledged = await step(action, 'commit')
        if (acknowledged) {
          verified[action] = '平台已确认该动作'
          continue
        }
      }
      await wait(() => step(action, 'observe'))
      verified[action] = '平台原通知已确认'
    }
    return { state: 'confirmed', verified, evidence: '批准动作均已核验' }
  } catch (error) {
    return { ...execution.failure(error), verified }
  }
}
