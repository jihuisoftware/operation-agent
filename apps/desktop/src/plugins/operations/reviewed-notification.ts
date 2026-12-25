import { type BrowserExecution, BrowserExecutionError } from './browser-execution'
import { navigateGuest } from './browser-navigation'
import { READINESS_MS, SCRIPT_MS } from './browser-timeouts'
import { waitForRead } from './browser-wait'
import { inspectLoginPage } from './login-page'
import { waitForNotifications } from './notification-page'
import { readNotificationRow } from './notification-row'
import { type ReviewAction, reviewedRow, type ReviewPhase, type ReviewTarget } from './reviewed-notification-page'
import type { Api, BrowserCommand, Guest } from './types'
import { consumeWrite } from './write-session'
import { zhihuAccount, zhihuSources, zhihuTab } from './zhihu-notifications'

function reviewTarget(payload: BrowserCommand['payload'], source: ReviewTarget['source']): ReviewTarget {
  return {
    platform: payload.platform,
    account: payload.account_id,
    target: payload.target,
    key: payload.item.notification_key,
    post: payload.item.comment_id ? payload.item.note_id : undefined,
    aliases: payload.item.notification_aliases,
    reply: payload.proposal.reply,
    ...(payload.edited ? {edited:payload.edited} : {}),
    ...(payload.phone_check ? {original:{sender:payload.item.sender_id,text:payload.item.text,content:payload.item.content}} : {}),
    source
  }
}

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

    try {
      await api('/worker/message-review-check', { command_id: command.id, worker, submitting })
    } catch (error) {
      execution.assert()
      throw new BrowserExecutionError(String(error), 'REVIEW_CHECK_FAILED')
    }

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

    execution.loginSignal = 'unreadable'

    if (zhihu) {await run('(' + zhihuAccount.toString() + ')(true)')}
    await wait(async () => {
      const account = await run<string>(identity + '()')
      execution.loginSignal = !account ? 'unreadable' : account === payload.account_id ? undefined : 'mismatch'

      return account === payload.account_id
    })
    await execution.logLoginCheck?.('before', 'logged_in')
    const source = payload.source as 'reply' | 'follow'

    const protectTab = async () => {
      await check()

      if ((await run<string>(identity + '()')) !== payload.account_id) {throw Error('通知账号已变化')}
    }

    const openSource = async () => {
      if (zhihu) {
        let scans = 0
        await wait(async () => {
          const alias = execution.strategy?.alias(source)

          const ready = await run<boolean>(
            '(' +
              zhihuTab.toString() +
              ')(' +
              JSON.stringify(zhihuSources[source]) +
              ',' +
              !alias +
              ',' +
              JSON.stringify(alias || '') +
              ')'
          )

          if (!ready && execution.strategy && ++scans === 4)
            {await execution.strategy.recover(source, 'tabs', payload.account_id, protectTab)}

          return ready
        })

        if (execution.strategy?.alias(source)) {
          await protectTab()
          await execution.strategy.verify(source, true)
        }
      } else {
        await waitForNotifications(source, run, execution, sleep, READINESS_MS, {
          identity: payload.account_id,
          check: protectTab
        })
      }
    }

    await openSource()
    const target = reviewTarget(payload, source)

    const step = (action: ReviewAction, phase: ReviewPhase) =>
      run<boolean | null>(
        '(' +
          reviewedRow.toString() +
          ')(' +
          [
            JSON.stringify(target),
            JSON.stringify(action),
            JSON.stringify(phase),
            '(' + readNotificationRow.toString() + ')',
            identity,
            JSON.stringify(Boolean(execution.strategy))
          ].join(',') +
          ')'
      )

    const observe = async (action: ReviewAction, phase: 'observe' | 'verify') => {
      if (!execution.strategy) {return step(action, phase)}
      const read = async () => {
        await protectTab()
        return step(action, phase)
      }
      return execution.strategy.recovery.read('review-' + phase + '-' + action, read, value => value !== null, sleep)
    }

    async function checkPhoneReply() {
      if (!payload.phone_check || payload.verify_only !== true || target.platform !== 'xiaohongshu' || source !== 'reply') {
        throw new BrowserExecutionError('手机回复只允许只读核对', 'REVIEW_CHECK_FAILED')
      }

      await check()
      const matched = await observe('reply','verify')
      await check()

      const marker = payload.edited ? 'edited_match' : 'phone_match'

      return matched === true
        ? {state:'confirmed',submitted:false,[marker]:command.id,evidence:'原评论下的回复账号及文字一致'}
        : {state:'unknown',submitted:false,error:'网页尚未确认相同回复，请在手机核对，勿重复发送'}
    }

    if ('phone_check' in payload) {return await checkPhoneReply()}

    async function submit(action: ReviewAction) {
      if (action === 'reply') {await step(action, 'prepare')}
      await check(!command.write_attempt)
      await execution.submission()
      await consumeWrite(execution, api, worker, action)

      return step(action, 'commit')
    }

    const notApplied: ReviewAction[] = []

    for (const action of payload.proposal.actions as ReviewAction[]) {
      await check()

      if (verified[action]) {continue}

      if (payload.verify_only || notApplied.length) {
        const observed = await observe(action, 'verify')

        if (observed === null) {return { state: 'unknown', verified, error: '原通知未提供明确的执行结果' }}

        if (observed) {verified[action] = '平台原通知已确认'}
        else {notApplied.push(action)}

        continue
      }

      const applied = await observe(action, 'observe')
      if (applied === null) {throw new Error('未能唯一定位原通知及账号')}
      if (!applied) {
        const acknowledged = await submit(action)

        if (acknowledged) {
          verified[action] = '平台已确认该动作'

          continue
        }
      }

      const observed = await waitForRead(() => step(action, 'verify'), value => value === true,
        READINESS_MS, true, sleep, execution)

      if (observed === null) {return { state: 'unknown', verified, error: '等待平台回执超时，尚未确认执行结果，请重新核验' }}

      if (observed) {verified[action] = '平台原通知已确认'}
      else {notApplied.push(action)}
    }

    if (notApplied.length) {
      return { state: 'failed', verified, not_applied: notApplied, error: '核验结果：平台显示动作未完成，可重新执行' }
    }

    return { state: 'confirmed', verified, evidence: '批准动作均已核验' }
  } catch (error) {
    const failure = execution.failure(error)

    if (failure.error_code === 'REVIEW_CHECK_FAILED' && !failure.submitted) {
      return { ...failure, state: 'failed', verified }
    }

    return { ...failure, verified }
  }
}
