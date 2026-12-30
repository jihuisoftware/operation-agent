import { pageScript } from './browser-document'
import { BrowserExecution, BrowserExecutionError } from './browser-execution'
import { commentMode, observedInteraction, openInteraction, openInventory, readCommentNote, verifyInteraction } from './browser-inventory'
import { navigateGuest } from './browser-navigation'
import { READINESS_MS, workerRequestTimeout } from './browser-timeouts'
import { type BrowserTrace, unrecordedTrace } from './browser-trace'
import { BrowserReadinessError, waitForRead } from './browser-wait'
import { collectionScript, readInventory } from './collection-page'
import { xhsCommentDom } from './comment-dom'
import { openCommentEditor } from './comment-entry'
import { xhsInteractionDom } from './interaction-dom'
import { confirmLogin } from './login-evidence'
import { inspectLoginPage } from './login-page'
import { waitForNotifications } from './notification-page'
import { xhsPage } from './page'
import { xhsReady } from './page-ready'
import { publicationBaseline, resolvePublication, submissionReceipt } from './publication'
import { publicationPage } from './publication-page'
import { xhsImagesReady, xhsPublishControl } from './publish-control'
import { checkPublishResult } from './publish-layout'
import { verifyPublishLogin } from './publish-login'
import { publishPost, UploadNotReadyError } from './publish-post'
import { boundInventory } from './read-session'
import type { Api, BrowserCommand, Guest, OperationsState } from './types'
import { visualPublishAction } from './visual-publish-page'
import { strategyFor } from './web-automation/engine'
import { consumeWrite } from './write-session'
import { receiveXhs } from './xhs-notifications'

const HOME = 'https://www.xiaohongshu.com'

function searchQuery(words: string[] = [], topic: string) {
  const keywords = words.map(word => word.trim()).filter(Boolean)

  return encodeURIComponent((keywords.length ? keywords : [topic]).join(' '))
}

async function evaluateGuest(guest: Guest, expression: string) {
  const result = await guest.executeJavaScript(
    `(() => { try { return ${expression}; } catch (error) { return { __operations_error: error instanceof Error ? error.message : String(error) }; } })()`
  )

  if (result?.__operations_error) {
    throw new Error(result.__operations_error)
  }

  return result
}

export async function executeBrowser(
  command: BrowserCommand,
  guest: Guest,
  request: Api,
  sleep?: (ms: number) => Promise<unknown>,
  trace: BrowserTrace = unrecordedTrace,
  worker?: string,
  context?: BrowserExecution
) {
  const execution = context || new BrowserExecution(command, guest)

  try { return await executeCommand(command, guest, request, trace, execution, sleep, worker) } catch (error) {
    return execution.failure(error)
  } finally { if (!context) { execution.finish() } }
}

function policyForCommand(command: BrowserCommand) {
  const {retry_action_id, readonly_inventory} = command.payload

  return command.kind === 'account' && retry_action_id && !readonly_inventory ? '/policy?login_check=true' : '/policy'
}

async function executeCommand(command: BrowserCommand, guest: Guest, request: Api, trace: BrowserTrace,
  execution: BrowserExecution, sleep?: (ms: number) => Promise<unknown>, worker?: string) {
  const api: Api = (path, body, method) => execution.wait(() => request(path, body, method), workerRequestTimeout(path), false, `后台接口 ${path}`)
  const payload = command.payload
  const { readingNote, sameNote } = commentMode(command)
  let baseline = payload.baseline
  let receipt: Record<string, any> = {}
  const policyPath = policyForCommand(command)
  const initial = await api<OperationsState>(policyPath)

  if (initial.version !== payload.policy_version) {
    return { state: 'blocked', error: '任务使用的规则已失效', submitted: false, dispatch_state: execution.dispatchState }
  }

  bindStrategy(command, initial, execution, api, worker)

  const check = async () => {
    execution.assert()
    const current = await api<OperationsState>(policyPath)
    execution.block(current.execution_block)
    execution.assert()

    if (current.web_held) { throw new BrowserReadinessError('网页控制已暂停，当前动作尚未提交', 'CONTROL_PAUSED') }

    if (
      (current.run_epoch !== undefined && (!current.run_epoch || current.run_epoch !== payload.run_epoch)) ||
      Date.now() / 1000 > command.expires ||
      current.version !== initial.version ||
      !current.policy.enabled ||
      current.policy.paused
    ) {
      throw new Error('任务过期、规则变更或已暂停')
    }

    if (command.kind !== 'account' && !payload.account_id) {
      throw new Error('任务尚未识别登录账号，请重新执行')
    }

    if (current.policy.account_id && payload.account_id && current.policy.account_id !== payload.account_id) {
      throw new BrowserExecutionError('账号配置与任务不匹配', 'ACCOUNT_CHANGED')
    }
  }

  const runPage = async (operation: string, data: Record<string, unknown> = payload) => {
    await check()
    const url = new URL(guest.getURL())
    execution.page(url)

    if (url.protocol !== 'https:' || !['www.xiaohongshu.com', 'creator.xiaohongshu.com'].includes(url.hostname)) {
      throw new Error('当前网页不是任务目标平台')
    }

    execution.login.begin(operation)

    const identity = await confirmLogin(
      () => pageScript(guest, execution, () => evaluateGuest(guest, `(${inspectLoginPage.toString()})(${JSON.stringify('xiaohongshu')}, true)`), '网页脚本：登录识别', sleep),
      () => guest.getURL(), execution, operation === 'account' || operation === 'collection', sleep,
      operation === 'account' ? async () => {
        await check()

        if (guest.getURL() === `${HOME}/explore` && !guest.isLoadingMainFrame?.()) {
          await navigateGuest(guest, `${HOME}/explore`, sleep, execution, true)
        }
      } : undefined
    )

    if (operation === 'account') { return identity }

    execution.observe(identity.state, identity.account_id)
    execution.assert()
    await execution.logLoginCheck?.('during', identity.state, identity.signal)

    if (operation === 'notification-check') { return identity }

    if (operation === 'collection') {
      if (identity.state !== 'logged_in' || !data.account_id || identity.account_id !== data.account_id) {
        throw new BrowserExecutionError('未确认当前页面的采集账号，请检查内嵌窗口', 'BROWSER_UNAVAILABLE')
      }

      return pageScript(guest, execution, () => evaluateGuest(guest, collectionScript(data, Boolean(execution.strategy))), '读取小红书笔记资料', sleep)
    }

    if (operation === 'ready') {
      return pageScript(guest, execution, () => evaluateGuest(
        guest,
        `(${xhsReady.toString()})(${JSON.stringify(data)}, (${xhsPublishControl.toString()}), (kind => (${xhsInteractionDom.toString()}).call(null, kind, (${xhsCommentDom.toString()}))), (${xhsImagesReady.toString()}))`
      ), `网页脚本：${data.phase}就绪`, sleep)
    }

    if (operation.startsWith('publication:')) {
      return pageScript(guest, execution, () => evaluateGuest(
        guest,
        `(${publicationPage.toString()})(${JSON.stringify({ operation: operation.slice(12), payload: data })})`
      ), `网页脚本：${operation}`, sleep)
    }

    if (data.kind === 'follow') { data = { ...data, follow_terms: initial.policy.follow_terms } }
    const commit = ['commit-post', 'commit-interaction', 'visual-submit'].includes(operation)
    const visual = operation.startsWith('visual-') ? ', (' + visualPublishAction.toString() + ')' : ''

    const beforeSubmit = async () => {
      if (command.kind === 'publish' && (command.write_attempt || payload.run_epoch !== undefined)) {
        await verifyPublishLogin(execution, api, check, worker)
      } else {
        await check()
      }
    }

    return pageScript(guest, execution, () => evaluateGuest(
      guest,
      `(${xhsPage.toString()})(${JSON.stringify({ operation, payload: data })}, (${xhsPublishControl.toString()}), (kind => (${xhsInteractionDom.toString()}).call(null, kind, (${xhsCommentDom.toString()}))), (${xhsImagesReady.toString()})${visual})`
    ), `网页脚本：${operation}`, sleep, commit ? beforeSubmit : undefined, async () => { await consumeWrite(execution, api, worker) })
  }

  const page = async (operation: string, data: Record<string, unknown> = payload) => {
    const run = () => runPage(operation, data)

    if (operation === 'inventory') {
      const result = execution.strategy
        ? await execution.strategy.recovery.read(operation, () => runPage(operation, {...data, report_unreadable:true}), value => !value.unreadable, sleep)
        : await run()

      if (result.unreadable) {throw new BrowserReadinessError(result.reason)}

      return result
    }

    if (!execution.strategy) {return run()}

    // Both scripts explicitly return an unopened result before any navigation.
    if (operation === 'open-messages' || operation === 'open-note') {
      return execution.strategy.recovery.read(operation, run, result => Boolean(result.opened), sleep)
    }

    if (command.kind === 'verify' && ['verify-direct-reply','interaction-result'].includes(operation)) {
      return execution.strategy.recovery.read(operation, run, result => result.state !== 'unknown' || observedInteraction(result), sleep)
    }

    return run()
  }

  const navigate = async (url: string, reload = false) => {
    await check()
    const target = new URL(url)

    if (target.protocol !== 'https:' || !['www.xiaohongshu.com', 'creator.xiaohongshu.com'].includes(target.hostname)) {
      throw new Error('导航地址不属于小红书')
    }

    await navigateGuest(guest, target.href, sleep, execution, reload)
  }

  const ready = async (phase: string, data = payload) => {
    let reason = ''
    let hiddenShape = ''

    try {
      return await waitForRead(
        async () => {
          const result = await page('ready', { phase, payload: data })
          reason = result.reason || ''
          checkPublishResult(result)

          if (result.comment_changed) { throw new BrowserReadinessError(reason, 'COMMENT_CONTEXT_CHANGED') }

          if (result.unavailable) { throw new BrowserReadinessError(reason, 'PAGE_UNAVAILABLE') }

          if (phase === 'comment-editor') {
            if (result.comment_draft) { throw new BrowserReadinessError(reason, 'COMMENT_DRAFT_PRESENT') }

            if (result.comment_drift) {
              throw new BrowserExecutionError(`${reason}，已跳过这篇笔记，未发送评论。`, 'COMMENT_LAYOUT_CHANGED')
            }
          }

          if (phase === 'comment-submit') {
            // The composer can fade in after input. Allow one read-only poll
            // before permission, only for the same unambiguous control.
            if (!hiddenShape && result.comment_hidden_shape) {
              hiddenShape = result.comment_hidden_shape

              return result
            }

            if (result.comment_drift || (hiddenShape && hiddenShape !== result.comment_layout)) {
              const detail = result.comment_drift ? reason : '发送控件在显示过程中发生变化'
              throw new BrowserExecutionError(`${detail}，已跳过这篇笔记，未发送评论。`, 'COMMENT_LAYOUT_CHANGED')
            }
          }

          return result
        },
        result => result.ready === true,
        phase === 'comment-editor' ? 8000 : READINESS_MS,
        false,
        sleep,
        execution,
        phase
      )
    } catch (error) {
      if (error instanceof BrowserExecutionError && error.code === 'COMMENT_LAYOUT_CHANGED') { throw error }
      const message = `${phase}${data.label ? `「${data.label}」` : ''}：${error instanceof Error ? error.message : String(error)}${reason ? `；${reason}` : ''}`

      if (error instanceof BrowserExecutionError) { throw new BrowserExecutionError(message, error.code) }

      if (error instanceof BrowserReadinessError) {
        const waiting = phase === 'comment-editor' && error.code === 'PAGE_NOT_READY'
        throw new BrowserReadinessError(message, waiting ? 'COMMENT_EDITOR_NOT_OPEN' : error.code)
      }

      throw new Error(message)
    }
  }

  const clickLabel = async (label: string) => {
    await ready('label', { label })
    await page('click-label', { label })
  }

  const publication = {
    read: (operation: string, data: Record<string, any>) => page(`publication:${operation}`, data),
    navigate,
    trace,
    execution,
    sleep,
    images: (urls: string[]) =>
      api<{ state: string; evidence: string }>('/worker/verify-images', { command_id: command.id, worker, urls })
  }

  try {
    const identity = await trace.step('account', async () => {
      execution.login.begin('account')

      if (sameNote) {
        if (!guest.getURL().startsWith(HOME + '/')) { throw new BrowserReadinessError('原笔记页面已关闭') }
      } else if (!readingNote || !guest.getURL().startsWith(HOME + '/search_result?')) {
        await navigate(`${HOME}/explore`)
      }

      return page('account')
    })

    execution.observe(identity.state, identity.account_id)
    execution.assert()

    if (identity.state !== 'logged_in' || !identity.account_id) {
      throw new BrowserExecutionError('登录状态仍未确认，请等待页面加载完成后手动继续', 'BROWSER_UNAVAILABLE')
    }

    if (accountMismatch(command.kind, identity.account_id, payload.account_id)) {
      throw new BrowserExecutionError('当前登录账号不匹配，已停止执行', 'ACCOUNT_CHANGED')
    }

    const locations: Record<string, string> = {
      comment: `${HOME}/search_result?keyword=${searchQuery(payload.keywords, initial.policy.topic)}`,
      reply: `${HOME}/notification`,
      follow: `${HOME}/user/profile/${encodeURIComponent(payload.account_id)}`
    }

    if (payload.notification_sources && (command.kind === 'inbox' ||
      (command.kind === 'account' && payload.readonly_inventory === 'notifications'))) {
      if (!worker) { throw new Error('收件任务缺少执行窗口') }

      const result = await trace.step('inventory', () => receiveXhs(payload.notification_sources, {
        commandId: command.id, worker, account: identity.account_id, api, execution, sleep,
        open: reload => navigate(locations.reply, reload),
        check: async () => { await page('notification-check') },
        run: script => pageScript(guest, execution, () => evaluateGuest(guest, script), '读取通知页签', sleep)
      }))

      return { ...identity, ...result }
    }

    if (command.kind === 'account') {
      if (!payload.readonly_inventory) { return identity }

      if (boundInventory(command)) {
        return await readInventory(execution, initial.policy.modules, navigate, page, sleep)
      }

      if (payload.readonly_inventory === 'notifications') {
        return await trace.step('inventory', async () => ({
          ...identity, ...await readNotifications(payload.notification_source, identity.account_id, guest, execution, navigate, locations.reply, sleep)
        }))
      }

      if (payload.readonly_inventory !== 'comment') { throw new Error('未知的只读网页检查类型') }

      return trace.step('inventory', async () => {
        const readOnly = { ...payload, kind: 'comment', account_id: identity.account_id }
        await openInventory(readOnly, { navigate, page: operation => page(operation, readOnly),
          ready: phase => ready(phase, readOnly), clickLabel, locations })
        const items = await page('inventory', readOnly)

        return { ...identity, ...items, probe: 'account_and_search' }
      })
    }

    if (command.kind === 'verify') {
      if (payload.kind === 'publish') {
        return await resolvePublication(
          publication,
          payload,
          payload.previous_result || { state: 'unknown', url: payload.result_url },
          baseline
        )
      }

      return await verifyInteraction(payload, { navigate, page, ready, clickLabel, locations }, execution, sleep)
    }

    if (command.kind === 'inbox') {
      return await trace.step('inventory', async () => {
        if (readingNote) {
          return readCommentNote(payload, { navigate, page, ready, clickLabel, locations }, execution, sleep)
        }

        if (payload.notification_source) {
          return readNotifications(payload.notification_source, identity.account_id, guest, execution, navigate, locations.reply, sleep)
        }

        await openInventory(payload, { navigate, page, ready, clickLabel, locations })

        const inventory = await page('inventory')

        return payload.kind === 'dm' ? {...inventory, account_id:identity.account_id} : inventory
      })
    }

    if (command.kind === 'publish') {
      baseline = await publicationBaseline(publication, payload)
      await publishPost(command, initial.policy.publish_method, { guest, execution, api, navigate, clickLabel, page, ready, trace, worker, sleep, visualFallback:initial.policy.web_visual_fallback===true, check })
      receipt = await trace.step('receipt', () =>
        waitForRead(
          () => page('post-result'),
          result => result.state !== 'unknown',
          READINESS_MS,
          true,
          sleep,
          execution
        )
      )

      return submissionReceipt(receipt, baseline)
    }

    await trace.step('open_interaction', async () => {
      if (sameNote) { return ready('interaction') }
      await openInteraction(payload, { navigate, page, ready, clickLabel, locations })
    })

    const prepared = await trace.step('prepare_interaction', async () => {
      if (!sameNote) { await ready('interaction') }

      if (payload.kind === 'comment') { await openCommentEditor(guest, execution, page, ready) }

      return page('prepare-interaction')
    })

    if (prepared.already_following === true) {
      return { state: 'confirmed', evidence: '已在目标用户处确认关注关系', url: guest.getURL() }
    }

    payload.before_count = prepared.before_count

    if (payload.kind === 'comment') {
      payload.comment_baseline = prepared.comment_baseline
      payload.comment_layout = commentLayout(await ready('comment-submit'))
    }

    await trace.step('submit_interaction', async () => {
      await check()

      const result = await page('commit-interaction')

      if (payload.kind === 'comment' && result.comment_drift) {
        throw new BrowserExecutionError('取得许可后发送控件已变化，请在原评论记录中核对这篇笔记的结果，勿重复发送。', 'COMMENT_LAYOUT_CHANGED')
      }

      return result
    })

    return await trace.step('verify_interaction', () =>
      waitForRead(
        () => page('interaction-result'),
        observedInteraction,
        READINESS_MS,
        true,
        sleep,
        execution
      )
    )
  } catch (error) {
    return failureReceipt(execution, error, receipt, baseline)
  }
}

function commentLayout(checked: { comment_layout?: string }) {
  if (!checked.comment_layout) {
    throw new BrowserExecutionError('无法确认主动评论发送控件，已跳过这篇笔记，未发送评论。', 'COMMENT_LAYOUT_CHANGED')
  }

  return checked.comment_layout
}

function failureReceipt(execution: BrowserExecution, error: unknown, receipt: Record<string, any>, baseline: unknown) {
  if (error instanceof UploadNotReadyError) {
    return {state:'failed', submitted:false, dispatch_state:'not_started', error_code:'UPLOAD_NOT_READY',
      error:error.message, baseline}
  }

  const result = execution.failure(error)

  if (result.submitted && receipt.state && receipt.state !== 'unknown') { result.state = 'submitted' }

  return { ...receipt, baseline, ...result, error_code: error instanceof BrowserReadinessError ? error.code : result.error_code }
}

function accountMismatch(kind: BrowserCommand['kind'], actual: string, expected?: string) {
  return kind !== 'account' && actual !== expected
}

async function readNotifications(source: string, account: string, guest: Guest, execution: BrowserExecution,
  navigate: (url: string) => Promise<void>, url: string, sleep?: (ms: number) => Promise<unknown>) {
  await navigate(url)

  const items = await waitForNotifications(source, script =>
    pageScript(guest, execution, () => evaluateGuest(guest, script), '读取通知页签', sleep), execution, sleep)

  return { items, notification_source: source, account_id: account }
}

function bindStrategy(
  command: BrowserCommand,
  initial: OperationsState,
  execution: BrowserExecution,
  api: Api,
  worker?: string
) {
  if (command.web_method === 'hybrid' && initial.policy.publish_method !== 'hybrid') {
    throw new Error('网页操作方式已经改变，请重新发起任务')
  }

  if (initial.policy.publish_method === 'hybrid') {
    execution.strategy ??= strategyFor({ ...command, web_method: 'hybrid' }, execution, api, worker)
  }
}
