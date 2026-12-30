import { host, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { AssistantAvatar } from './assistant-avatar'
import { type ActiveBrowserExecution, notificationPage, runBrowserCommand } from './browser-command'
import { browserDockStyle, useBrowserDock } from './browser-dock'
import type { ExecutionBlock } from './browser-execution'
import { type BrowserPower, createBrowserPower } from './browser-power'
import { BACKEND_MS, workerRequestTimeout } from './browser-timeouts'
import { BrowserToolbar } from './browser-toolbar'
import { useCollectedNoteNavigation } from './collected-note-navigation'
import { createExecutionClock } from './execution-clock'
import { recordWorkerCommand } from './login-diagnostics'
import { $loginNavigation, $loginNavigationOwner, sameLoginOwner } from './login-state'
import { ManualPlatformPage, PlatformLoginPage, PlatformPageFrame, PlatformPageTabs, usePlatformPages } from './platform-pages'
import { currentRead, lessonWindow } from './read-session'
import { $showOperationsBrowser, beginBrowserActivity } from './state'
import type { Api, BrowserCommand, Guest, ReadEndpoint } from './types'
import { useLoginObservation } from './use-login-observation'
import { useOperationsGuest } from './use-operations-guest'
import { usePlatformLogin } from './use-platform-login'
import { useWebTakeover, type WebControlState } from './use-web-takeover'
import { useWorkerDiagnostics } from './use-worker-diagnostics'
import { WebAssistant } from './web-automation/panel'
import { WorkerBoundary } from './worker-boundary'
import { AccountViewHeader, currentWriter, type HeartbeatIssues, type WriteOwner } from './workspace-browser-header'
import { operatorDestination, recordAction, type Reminder } from './workspace-notices'
import { $workspaceBrowser, $workspaces, loadWorkspaces, type OperationScope, ownerKey, scopePath } from './workspace-state'
import { currentWrite, withAttempt } from './write-session'

interface WorkerOwner extends ReturnType<typeof host.state.requestOwner.get> {
  account_id?: string
  business_id?: string
  topic_id?: string
}

// Tagged requests remain pinned when another profile is visible. Untagged requests
// follow the primary route, so a legacy worker is safe only while it still owns it.
function ownsWorkerRoute(owner: WorkerOwner) {
  if (owner.connectionId) { return true }

  return host.state.gateway.get() === 'open' && !host.activeConnectionId() &&
    ownerKey(host.state.requestOwner.get()) === ownerKey(owner)
}

function loginBusy(owner: WorkerOwner) {
  const navigating = $loginNavigationOwner.get()

  return Boolean($loginNavigation.get() && navigating && sameLoginOwner(navigating, owner))
}

interface ReportNotice { id: string; day: string; label?: string; record_id?: string; scope?: OperationScope }

function noticeIdentity(ctx:PluginContext,owner:WorkerOwner,scope?:OperationScope){
  if(!scope){return {}}
  const business=$workspaces.get()[ownerKey(owner)]?.catalog?.businesses.find(b=>b.id===scope.business_id)

  if(!business){return {}}

  return {title:business.name+' · '+(business.assistant?.name||'业务助手'),identity:<AssistantAvatar business={business.id} ctx={ctx} kind="notice" owner={owner} profile={business.assistant} size={20}/>}
}

function reportNotice(ctx:PluginContext,report: ReportNotice | null | undefined, previous: string, disposed: boolean, owner: WorkerOwner) {
  if (disposed || !report || report.id === previous) { return previous }
  host.notify({ kind: 'info', ...noticeIdentity(ctx,owner,report.scope), message: `${report.label || ''} · ${report.day} 运营日报已生成，请到首页查看`, action: recordAction(owner, report.scope, `/overview?tab=reports&record=${encodeURIComponent(report.record_id || report.id)}`) })

  return report.id
}

function Worker({
  scope,
  ctx,
  visible
}: {
  scope: WorkerOwner
  ctx: PluginContext
  visible: boolean
}) {
  const [status, setStatus] = useState('等待连接')
  const [taskLabel, setTaskLabel] = useState('')
  const [writer, setWriter] = useState<WriteOwner>()
  const [issues, setIssues] = useState<HeartbeatIssues>()
  const container = useRef<HTMLDivElement>(null)
  const surface = useRef<HTMLElement>(null)
  const execution = useRef<ActiveBrowserExecution>({ pending: null })
  const [worker] = useState(() => crypto.randomUUID())

  const powerControl = useRef<BrowserPower | null>(null)
  const connection = useCallback(() => powerControl.current?.currentConnection() ?? null, [])
  execution.current.worker = worker
  const { guest, loading, error, reopen, replace, back } = useOperationsGuest(scope, container)
  const [pollFailure, setPollFailure] = useState<{ owner: WorkerOwner; guest: Guest; message: string }>()
  const pollError = pollFailure?.owner === scope && pollFailure.guest === guest ? pollFailure.message : undefined
  const [lesson, setLesson] = useState<{ owner: WorkerOwner; guest: Guest; key: string }>()
  const lessonKey = lesson?.owner === scope && lesson.guest === guest ? lesson.key : undefined

  useWorkerDiagnostics(guest, worker, scope, true)
  const pages = usePlatformPages(guest, scope)
  const { forNotifications, replacePlatform } = pages

  useEffect(() => {
    const active = document.activeElement

    if (!visible && active instanceof HTMLElement && surface.current?.contains(active)) {
      active.blur()
    }
  }, [visible])

  const api = useMemo<Api>(
    () => (path, body, method) => {
      const selected = scope.business_id && scope.topic_id ? { business_id: scope.business_id, topic_id: scope.topic_id } : null
      const polling = path === '/worker/poll' && scope.account_id

      return ctx.rest(polling ? '/workspaces/worker/poll' : selected ? scopePath(path, selected) : path, {
        owner: scope,
        method: method || (body ? 'POST' : 'GET'),
        body: polling ? { ...(body as object), account_id: scope.account_id } : body,
        timeoutMs: workerRequestTimeout(path)
      })
    },
    [ctx, scope]
  )

  // Login observations belong to the account's fixed scope, never an in-flight task's scope.
  const loginApi = useMemo<Api>(() => (path, body, method) => ctx.rest(
    scope.business_id && scope.topic_id ? scopePath(path, { business_id: scope.business_id, topic_id: scope.topic_id }) : path,
    { owner: scope, method: method || (body ? 'POST' : 'GET'), body, timeoutMs: 15000 }
  ), [ctx, scope])

  const { manual, revision: controlRevision, takeOver, acquire, release, reconcile } = useWebTakeover({ api: loginApi, guest, worker, execution, onStatus: setStatus })

  useCollectedNoteNavigation(scope, guest, pages.select, acquire)

  // Command scope is a server-issued request token, never a mirror of the selected UI scope.

  // The ref exposes this effect's controller to the retry button; it does not mirror reactive state.
  // eslint-disable-next-line no-restricted-syntax
  useEffect(() => {
    const executionState = execution.current
    let disposed = false
    const ownsRoute = () => !disposed && ownsWorkerRoute(scope)
    let running = false
    let polling = false
    let reportSeen = ''
    const noticeSeen = new Set<string | number>()
    const reminders = new Set<string>()
    let acknowledged: string[] = []
    let finishActivity: (() => void) | undefined
    const powerApi: Api = (path, body, method) => ctx.rest(path, { owner: scope, method: method || (body ? 'POST' : 'GET'), body, timeoutMs: BACKEND_MS })
    const power = createBrowserPower({ ...scope, account_id: scope.account_id || 'local' }, powerApi, execution, setStatus, replace)
    powerControl.current = power

    let readEndpoint: ReadEndpoint | undefined

    const executeClaim = async (command: BrowserCommand & { scope?: OperationScope; topic_name?: string }) => {
      setTaskLabel(command.topic_name || '')

      const commandApi: Api = (path, body, method) => {
        const selected = command.scope || (scope.business_id && scope.topic_id ? { business_id: scope.business_id, topic_id: scope.topic_id } : null)

        const receipt = withAttempt(command, path, body)

        return ctx.rest(selected ? scopePath(path, selected) : path, { owner: scope, method: method || (body ? 'POST' : 'GET'),
          body: receipt, timeoutMs: workerRequestTimeout(path) })
      }

      const platform = notificationPage(command)
      let target: Guest

      try {
        if (!currentRead(command, readEndpoint)) { throw new Error('读取任务与当前连接不匹配，已停止执行') }

        if (!currentWrite(command, readEndpoint)) { throw new Error('写入任务与当前连接不匹配，已停止执行') }
        target = platform ? await forNotifications(platform) : guest

        if (!ownsRoute()) { return }

        if (manual.current) { throw new Error('执行窗口已切换或已人工接管') }
      } catch (reason) {
        if (!ownsRoute()) { return }
        await commandApi('/worker/ack', { id: command.id, worker, result: { state: 'blocked', submitted: false, error: String(reason) } })

        return
      }

      recordWorkerCommand('WORKER_EXECUTE', target, command)
      const answer = await runBrowserCommand(command, target, commandApi, worker, execution, clock.sleep, platform ? () => replacePlatform(platform) : replace, ownsRoute, power)

      if (!disposed && !manual.current) {
        setStatus(answer.error || '本次网页任务完成')
      }
    }

    const disconnect = (revision: number, sentAt: number) => {
      power.heartbeat(revision, sentAt, false)
      setIssues(undefined)
      setLesson(undefined)
      setWriter(undefined)
    }

    const pollWindow = async (allowed: boolean, revision: number, sentAt: number) => {
      const observedControl = controlRevision.current

      // Poll also heartbeats during a command; the server serializes the account across windows.
      const result = await api<{
        read_endpoint?: ReadEndpoint
        write_block?: string
        write_owner?: WriteOwner
        heartbeat_topics?: string[]
        heartbeat_issues?: HeartbeatIssues
        command: (BrowserCommand & { scope?: OperationScope; topic_name?: string }) | null
        takeover?: WebControlState
        execution_block?: ExecutionBlock | null
        cancel_commands?: string[]
        operator_notices?: Reminder[]
        latest_report?: ReportNotice
        publication_notices?: { id: number | string; platform: string; action_id: string; label?: string; scope?: OperationScope }[]
      }>('/worker/poll', {
        worker, read_protocol: 2, write_protocol: 1, web_protocol: 1, site_reply_protocol: 1, site_publish_protocol: 1, site_editor_protocol: 1, operator_notices: true, carryover_notices: true,
        carryover_inbox: true, carryover_drafts: true, carryover_evidence: true, notice_ack: acknowledged,
        busy: !allowed || running || manual.current || loginBusy(scope),
        takeover: manual.current,
        ...(!allowed || power.probeOnly ? { wake_only: true } : {})
      }).catch((reason: unknown) => {
        if (ownsRoute()) {
          disconnect(revision, sentAt)
          setPollFailure({ owner: scope, guest, message: reason instanceof Error ? reason.message : '连接异常' })
        }

        return null
      })

      if (!result || !ownsRoute()) { return }
      // Recover transport status without clearing a task or takeover error.
      setPollFailure(undefined)
      power.heartbeat(revision, sentAt, !result.heartbeat_topics || result.heartbeat_topics.includes(scope.topic_id!))
      setIssues(result.heartbeat_issues)

      readEndpoint = result.read_endpoint
      // The manual guest can load before this window's first successful poll.
      // An unchanged heartbeat must not reset the user's demonstration.
      const key = lessonWindow(readEndpoint)
      setLesson(previous => {
        if (!key) { return undefined }

        return previous?.key === key && previous.owner === scope && previous.guest === guest
          ? previous : { owner: scope, guest, key }
      })
      const active = execution.current.context

      if (active?.command.read_attempt && !currentRead(active.command, readEndpoint)) {
        active.abort('读取终端已断开或被接管', 'READ_SESSION_ENDED')
      }

      if (active?.command.write_attempt && !currentWrite(active.command, readEndpoint)) {
        active.abort('写入终端已断开或被接管，请核对原动作', 'CONTROL_PAUSED')
      }

      acknowledged = []

      for (const reminder of result.operator_notices || []) {
        if (!reminders.has(reminder.id)) {
          const destination = operatorDestination(reminder)

          host.notify({ kind: 'info', ...noticeIdentity(ctx,scope,reminder.scope), message: reminder.message, action: recordAction(scope, reminder.scope, destination) })
          reminders.add(reminder.id)
        }

        acknowledged.push(reminder.id)
      }

      reconcile(result.takeover, observedControl)
      execution.current.context?.block(result.execution_block)
      execution.current.context?.cancel(result.cancel_commands)

      if (!active && !result.takeover?.held) {
        setWriter(previous => key && result.write_block && !result.command ? currentWriter(previous, result.write_owner) : undefined)
        setStatus(previous => result.write_block || (previous === '等待连接' || previous.includes('由其他终端占用')
          ? '执行窗口已连接，等待任务' : previous))
      } else { setWriter(undefined) }

      return result
    }

    const poll = async () => {
      if (polling || !guest.isConnected || !ownsRoute()) {
        return
      }

      // A slow revalidation must not hold the heartbeat lock. Other ticks can
      // still report presence with busy + wake_only, never claiming a command.
      const revision = power.revision
      const allowed = await power.beforePoll(manual.current)

      if (!ownsRoute() || polling || revision !== power.revision || power.suspended || !guest.isConnected) { return }
      polling = true
      const sentAt = Date.now()
      let ownsPoll = true

      try {
        const pollEpoch = power.epoch
        const result = await pollWindow(allowed, revision, sentAt)

        if (!result || !ownsRoute()) { return }

        reportSeen = reportNotice(ctx,result.latest_report, reportSeen, disposed, scope)

        publishNotices(ctx,result.publication_notices, noticeSeen, disposed, scope)

        if (!result.command || running) {
          return
        }

        recordWorkerCommand('WORKER_CLAIM', guest, result.command)

        if (!await power.admit(result.command, worker, pollEpoch) || !ownsRoute()) { return }
        ownsPoll = false
        polling = false
        running = true
        const endActivity = beginBrowserActivity(scope, result.command.kind)
        finishActivity = endActivity
        guest.style.pointerEvents = 'none'
        setStatus('正在执行网页任务；慢网络加载最多等待 2 分钟，可人工接管中断')

        try {
          await executeClaim(result.command)
        } finally {
          endActivity()
          running = false
        }
      } catch (error) {
        if (ownsPoll && ownsRoute()) { disconnect(revision, sentAt) }

        if (ownsRoute()) {
          setStatus(error instanceof Error ? error.message : '连接异常')
        }
      } finally {
        if (ownsPoll) { polling = false }
      }
    }

    const unavailable = () => execution.current.context?.abort('网页进程已退出，请重新打开后手动继续', 'BROWSER_UNAVAILABLE')
    guest.addEventListener('render-process-gone', unavailable)
    const clock = createExecutionClock(() => void poll())
    void poll()

    return () => {
      disposed = true
      executionState.context?.abort('执行窗口已关闭或切换，停止旧任务', 'BROWSER_UNAVAILABLE')
      guest.removeEventListener('render-process-gone', unavailable)
      finishActivity?.()
      power.dispose()

      if (powerControl.current === power) { powerControl.current = null }
      clock.dispose()
    }
  }, [scope, api, ctx, guest, worker, manual, controlRevision, reconcile, replace, forNotifications, replacePlatform])

  usePlatformLogin({ openPage: pages.openPage, openManual: pages.openManual, owner: scope, worker, takeOver, onStatus: setStatus })

  const currentTask = useCallback(() => {
    const context = execution.current.context

    return context?.guest === guest && !context.controller.signal.aborted ? context : undefined
  }, [guest])

  useLoginObservation({ api: loginApi, connection, guest, worker, platform: 'xiaohongshu', onStatus: setStatus, currentTask })


  const failed = (reason: unknown) => setStatus(String(reason))
  const tools = { ctx, owner: scope, worker, acquire, release }

  return (
    <section
      aria-hidden={!visible || undefined}
      aria-label="运营画面"
      className="flex flex-col overflow-hidden border-2 border-(--ui-stroke-secondary) bg-(--ui-surface-background) text-foreground"
      inert={!visible || undefined}
      ref={surface}
      style={browserDockStyle(visible)}
    >
      <AccountViewHeader issues={visible ? issues : undefined} scope={scope} taskLabel={taskLabel} windowKey={lessonKey} writer={visible ? writer : undefined} />
      {pollError && pages.active !== 'xiaohongshu' && <p className="break-all px-3 py-2 text-xs text-destructive" role="status">{pollError}</p>}
      {visible && <PlatformPageTabs active={pages.active} manualPages={pages.manualPages} opened={pages.opened} owner={scope} select={pages.select} />}
      <PlatformPageFrame name="小红书" visible={visible && pages.active === 'xiaohongshu'}>
        <BrowserToolbar
          back={() => void takeOver().then(back).catch(failed)}
          error={error}

          hide={() => $showOperationsBrowser.set(false)}
          loading={loading}
          login={() =>
            void takeOver()
              .then(() => guest.loadURL('https://www.xiaohongshu.com'))
              .catch(failed)
          }
          release={() => void release().catch(failed)}
          reopen={() => void takeOver().then(reopen).catch(failed)}
          retryCheck={() => { powerControl.current?.retry(); setStatus('准备重新检查账号') }}
          status={pollError || status}
          takeOver={() => void takeOver().catch(failed)}
        />
        <WebAssistant {...tools} guest={guest} home="https://www.xiaohongshu.com/explore" site="xiaohongshu" visible={visible && pages.active === 'xiaohongshu'} />
        <div className="min-h-0 flex-1" ref={container} />
      </PlatformPageFrame>
      {pages.manualPages.filter(page => pages.opened.includes(page.id)).map(page => (
        <ManualPlatformPage ctx={ctx} key={page.id+(pages.generations[page.id]??0)} lessonKey={lessonKey}
          monitor={{api:loginApi, connection,register:pages.register}} owner={scope} page={page} tools={tools}
          visible={visible && pages.active === page.id} worker={worker} />
      ))}
      {pages.opened.filter(platform => platform !== 'xiaohongshu' && !platform.startsWith('manual-')).map(platform => <PlatformLoginPage
        api={loginApi}
        connection={connection}
        key={platform + (pages.generations[platform] ?? 0)}
        owner={scope}
        partitionOrigin={platform === 'weibo' ? pages.weiboSite : undefined}
        platform={platform}
        register={pages.register}
        release={release}
        takeOver={takeOver}
        tools={tools}
        visible={visible && pages.active === platform}
        worker={worker}
      />)}
    </section>
  )
}

export function OperationsWorker({ ctx }: { ctx: PluginContext }) {
  const active = useValue(host.state.requestOwner)
  const shown = useValue($showOperationsBrowser)
  const visible = useBrowserDock(shown)
  const gateway = useValue(host.state.gateway)
  const [pinned, setPinned] = useState<WorkerOwner[]>([])

  // Boot publishes the request scope before the gateway has resolved its source.
  // Only a confirmed, explicitly routed owner can safely stay in the background.
  useEffect(() => {
    if (gateway !== 'open' || !active.profile || !active.connectionId) { return }

    setPinned(previous => previous.some(owner => ownerKey(owner) === ownerKey(active)) ? previous : [...previous, active])
  }, [active, gateway])

  const legacy = gateway === 'open' && active.profile && !active.connectionId && ownsWorkerRoute(active)
  const owners = legacy ? [...pinned, active] : pinned

  return <>{owners.map(owner => <AccountWorkers ctx={ctx} key={ownerKey(owner)} owner={owner} visible={visible && ownerKey(owner) === ownerKey(active)} />)}</>
}

function AccountWorkers({ ctx, owner, visible }: { ctx: PluginContext; owner: ReturnType<typeof host.state.requestOwner.get>; visible: boolean }) {
  const state = useValue($workspaces)[ownerKey(owner)]
  const browser = useValue($workspaceBrowser)[ownerKey(owner)]
  useEffect(() => {
    void loadWorkspaces(ctx, owner)
    const timer = setInterval(() => void loadWorkspaces(ctx, owner), 15000)

    return () => clearInterval(timer)
  }, [ctx, owner])
  const accounts = state?.catalog?.accounts || []
  const selectedAccount = browser?.business_id === state?.selected?.business_id ? browser?.account_id : state?.catalog?.businesses.find(b => b.id === state.selected?.business_id)?.account

  return <>{accounts.map(account => {
    const business = state?.catalog?.businesses.find(b => b.account === account.id && !b.archived && (state?.catalog?.current_business_id === undefined || b.id === state.catalog.current_business_id))
    const topic = state?.catalog?.topics.find(t => t.business_id === business?.id && !t.archived)

    return topic ? <OwnedAccountWorker accountId={account.id} businessId={topic.business_id} ctx={ctx} key={account.id} owner={owner} topicId={topic.id} visible={visible && account.id === selectedAccount} /> : null
  })}</>
}

function OwnedAccountWorker({ ctx, owner, accountId, businessId, topicId, visible }: {
  ctx: PluginContext; owner: ReturnType<typeof host.state.requestOwner.get>; accountId: string; businessId: string; topicId: string; visible: boolean
}) {
  const scope = useMemo(() => ({ ...owner, account_id: accountId, business_id: businessId, topic_id: topicId }), [owner, accountId, businessId, topicId])

  return <WorkerBoundary visible={visible}><Worker ctx={ctx} scope={scope} visible={visible} /></WorkerBoundary>
}

function publishNotices(
  ctx:PluginContext,
  notices: { id: number | string; platform: string; action_id: string; label?: string; scope?: OperationScope }[] | undefined,
  seen: Set<number | string>,
  disposed: boolean,
  owner: WorkerOwner
) {
  if (disposed) {
    return
  }

  for (const notice of notices || []) {
    // Earlier distribution receipts have no review action. Never let one
    // interrupt delivery of a command already claimed by this poll.
    if (typeof notice?.action_id !== 'string' || !notice.action_id || seen.has(notice.id)) {
      continue
    }

    seen.add(notice.id)
    host.notify({
      kind: 'info',
      ...noticeIdentity(ctx,owner,notice.scope),
      action: recordAction(owner, notice.scope, `/content?tab=published&record=${encodeURIComponent(notice.action_id)}`),
      message: `${notice.label || ''} · 发布审核${notice.platform === 'published' ? '已通过' : '未通过'}，请到内容页查看对应记录（${notice.action_id.slice(0, 8)}）`
    })
  }
}
