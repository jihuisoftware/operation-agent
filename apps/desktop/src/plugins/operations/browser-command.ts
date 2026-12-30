import type { RefObject } from 'react'

import { executeBrowser } from './browser'
import { BrowserExecution, evidenceDeadline } from './browser-execution'
import { type BrowserPower, interruption } from './browser-power'
import { BACKEND_MS } from './browser-timeouts'
import { createBrowserTrace } from './browser-trace'
import { resolveCommandIntent } from './command-intent'
import { executeReviewed } from './reviewed-notification'
import { deliverSiteReply, replyPlatform } from './site-delivery'
import { inspectEditor } from './site-editor-probe'
import { receiveSite } from './site-notifications'
import { publishSite } from './site-publisher'
import type { Api, BrowserCommand, Guest } from './types'
import { strategyFor } from './web-automation/engine'
import { receiveWeibo } from './weibo-notifications'
import { receiveZhihu } from './zhihu-notifications'

export interface ActiveBrowserExecution { pending: Promise<unknown> | null; worker?: string; context?: BrowserExecution | null }

export function notificationPage(command: BrowserCommand) {
  if (!resolveCommandIntent(command)) { return }

  if (command.kind === 'site_publish') {return command.payload.platform as string}

  if (command.kind === 'message_review' && command.payload.source === 'site_reply') {
    return replyPlatform(command.payload.platform)
  }

  if (command.kind === 'message_review' && command.payload.platform === 'zhihu') { return 'zhihu' }

  if (command.kind !== 'account') { return }

  switch (command.payload.readonly_inventory) {
    case 'site_editor': return command.payload.platform === 'zhihu' ? 'zhihu' : replyPlatform(command.payload.platform)
    case 'site_notifications': {
      const site=command.payload.platform

      if(typeof site!=='string'||!/^(?:bilibili|wechat|douyin|manual-[a-f0-9]{32})$/.test(site)){throw Error('未登记的通知平台')}

      return site
    }

    case 'weibo_notifications': return 'weibo'

    case 'zhihu_notifications': return 'zhihu'
  }
}

function authorizedDM(command: BrowserCommand) {
  return (command.kind === 'inbox' && command.payload.operator_dm === 'receive') ||
      (command.kind === 'verify' && command.payload.operator_dm === 'verify' && command.payload.verification_action_id && command.payload.item?.thread_id) ||
      (command.kind === 'interact' && command.payload.operator_dm === 'approved' && command.payload.item?.thread_id)
}

export async function runBrowserCommand(command: BrowserCommand, guest: Guest, api: Api, worker: string,
  active: RefObject<ActiveBrowserExecution>, sleep: (ms: number) => Promise<unknown>, replace: () => void, isActive: () => boolean, power?: BrowserPower): Promise<Record<string, any>> {
  const intent = resolveCommandIntent(command)

  if (!intent) {
    const result = { state: 'blocked', error_code: 'UNSUPPORTED_COMMAND', submitted: false,
      dispatch_state: 'not_started', error: '任务类型与执行能力不匹配，未开始网页操作' }

    await evidenceDeadline(() => api('/worker/ack', { id: command.id, worker, result }),
      Date.now() / 1000 + BACKEND_MS / 1000, BACKEND_MS)

    return result
  }

  const context = new BrowserExecution(command, guest)
  context.strategy = strategyFor(command, context, api, worker)

  context.logLoginCheck = async (stage, state, signal) => {
    context.assert()

    try {
      await evidenceDeadline(() => api('/worker/login-check', { id: command.id, worker, stage, state, signal }), command.expires)
    } catch {
      console.warn('本次任务的登录检查日志未确认写入')
    }

    context.assert()
  }

  active.current.context = context
  const trace = createBrowserTrace(command, guest, api, worker, context)

  let entry: Awaited<ReturnType<BrowserPower['begin']>>
  let acknowledged = false

  const pending = context.wait(async () => {
    entry = await power?.begin(command, guest, worker)
    context.assert()

    if (command.write_attempt && !entry) { throw new Error('写入任务需要本机提交记录，已停止执行') }

    context.beforeSubmission = async () => {
      if (!intent.maySubmit) { throw new Error('只读任务禁止提交') }

      if (entry) { await power!.phase(entry, 'submission_started') }
    }

    if (entry) { await power!.phase(entry, 'read_only') }

    context.assert()

    if ((command.payload.kind === 'dm' && !authorizedDM(command)) || (command.kind === 'message_review' && command.payload.source === 'dm')) {
      return { state: 'blocked', submitted: false, error: '互动仅处理通知，历史私信任务已停止' }
    }

    if (command.kind === 'site_publish') {return publishSite(context, api, worker, sleep)}

    if (command.kind === 'message_review') {
      if (command.payload.source === 'site_reply') {
        return deliverSiteReply(context, api, worker, sleep)
      }

      return executeReviewed(command, guest, api, worker, context, sleep)
    }

    const platform = notificationPage(command)

    if (command.payload.readonly_inventory==='site_editor') {return inspectEditor(context)}

    if (command.payload.readonly_inventory==='site_notifications'){
      return receiveSite(command,guest,api,context,sleep,worker)
    }

    if (platform) {
      const receive = platform==='zhihu'?receiveZhihu:receiveWeibo

      return receive(command, guest, api, context, sleep, worker)
    }

    return trace.step('execution', () => executeBrowser(command, guest, api, sleep, trace, worker, context))
  }, Math.max(1, command.expires * 1000 - Date.now()))

  active.current.pending = pending
  let answer: Record<string, any>

  try {
    try { answer = await pending } catch (error) { answer = context.failure(error) }
    const stopped = entry && await power!.interrupted(entry)

    if (stopped) { answer = interruption(stopped) }
    await evidenceDeadline(() => api(stopped ? '/worker/interrupted' : '/worker/ack', { id: command.id, worker, result: answer }), Date.now() / 1000 + BACKEND_MS / 1000, BACKEND_MS)

    if (entry) { await power!.finish(entry, Boolean(stopped)) }
    acknowledged = true

    return answer
  } finally {
    try {
      if (entry && !acknowledged) { await power!.abandon(entry) }
    } finally {
      context.finish()

      if (active.current.context === context) { active.current.context = null; active.current.pending = null }

      if (context.quarantined && isActive()) { replace() }
    }
  }
}
