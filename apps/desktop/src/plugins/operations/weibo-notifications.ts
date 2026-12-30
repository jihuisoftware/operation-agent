import type { BrowserExecution } from './browser-execution'
import { navigateGuest } from './browser-navigation'
import { SCRIPT_MS } from './browser-timeouts'
import { waitForRead } from './browser-wait'
import { inspectLoginPage } from './login-page'
import type { Api, BrowserCommand, Guest, OperationsState } from './types'
import { inboxPaths, weiboPage } from './weibo-page'

const tabs = { reply: ['评论', '提到我的'], reaction: ['赞'], follow: ['新增关注'] }
type Source = keyof typeof tabs
type Observation = ReturnType<typeof weiboPage>

function authorized(command: BrowserCommand, state: OperationsState, sources: Source[]) {
  const { policy } = state

  if (
    !policy.enabled ||
    policy.paused ||
    state.web_held ||
    state.version !== command.payload.policy_version ||
    (state.run_epoch !== undefined && (!state.run_epoch || state.run_epoch !== command.payload.run_epoch)) ||
    !policy.notification_platforms?.includes('weibo')
  ) {
    return false
  }

  return sources.every(
    source =>
      policy.modules[source === 'follow' ? 'follow' : 'dm'] &&
      (source === 'reaction' ? policy.receive_reactions : (policy.receive?.[source] ?? policy.allowed[source]))
  )
}

export async function receiveWeibo(
  command: BrowserCommand,
  guest: Guest,
  api: Api,
  context: BrowserExecution,
  sleep: (ms: number) => Promise<unknown>,
  worker?: string
) {
  const requested: unknown = command.payload.notification_sources

  if (
    !Array.isArray(requested) ||
    !requested.length ||
    requested.some(source => typeof source !== 'string' || !Object.hasOwn(tabs, source))
  ) {
    return { error: '请在运营计划中确认微博通知来源' }
  }

  const sources = [...new Set<Source>(requested)]

  const check = async () => {
    context.assert()
    const state = await api<OperationsState>('/policy')
    context.assert()

    if (!authorized(command, state, sources)) {return false}

    if (!command.payload.scheduled_read) {return true}

    if (!worker || !command.payload.expected_uid) {return false}

    const receipt = await api<{ ok: boolean }>('/worker/site-check', {
      id: command.id, worker, platform: 'weibo', identity: command.payload.expected_uid
    })

    context.assert()

    return receipt?.ok === true
  }

  const step = (label: string) => ({ 评论:'reply', 提到我的:'mention', 赞:'reaction', 新增关注:'follow' } as Record<string,string>)[label]

  const observe = (label = '', select = false, uid = ''): Promise<Observation> => {
    const args = JSON.stringify([label, select, uid, inboxPaths, context.strategy?.alias(step(label)) || ''])
    const script = `(${weiboPage.toString()})((${inspectLoginPage.toString()})("weibo"), ...${args})`

    return context.wait(() => guest.executeJavaScript(script), SCRIPT_MS, true, '读取微博通知')
  }

  const paused = { error: '微博收件已暂停或规则已变化，请重新接收' }

  if (!(await check())) {
    return paused
  }

  const initial = inboxPaths[tabs[sources[0]][0]] ?? inboxPaths.评论
  await navigateGuest(guest, 'https://weibo.com' + initial, sleep, context, true)

  const identity = await waitForRead(
    () => observe(),
    state => Boolean(state?.uid),
    15000,
    true,
    sleep,
    context
  )

  if (!identity?.uid) {
    return { error: '请到「运营平台」登录微博并完成验证，再重新接收', login_signal: 'timeout' }
  }

  const uid = identity.uid

  if (command.payload.expected_uid && uid !== command.payload.expected_uid) {
    return { error: '微博登录账号与当前业务上次收件账号不一致，请到「运营平台」切回原账号', login_signal: 'mismatch' }
  }

  await context.logLoginCheck?.('before', 'logged_in')

  const groups: Partial<Record<Source, unknown[]>> = {}
  const missing: string[] = []

  for (const source of sources) {
    for (const label of tabs[source]) {
      if (!(await check())) {
        return paused
      }

      const read = () =>
        readTab(observe, label, uid, context, sleep, async () => {
          if (!context.strategy) {
            return
          }

          await context.strategy.recover(step(label), 'tabs', uid, async () => {
            if (!(await check()) || (await observe())?.uid !== uid) {
              throw Error('微博账号或收件规则已变化')
            }
          })
        })

      let result = await read()

      if (result?.navigate && inboxPaths[label]) {
        if (!(await check())) {
          return paused
        }

        await navigateGuest(guest, 'https://weibo.com' + inboxPaths[label], sleep, context, true)
        result = await read()
      }

      if (result?.uid && result.uid !== uid) {
        return { error: '微博账号已切换，未导入本次通知', login_signal: 'mismatch' }
      }

      await context.strategy?.verify(step(label), Boolean(result?.items))

      if (!result?.items) {
        missing.push(label)
      } else {
        groups[source] = [...(groups[source] ?? []), ...result.items]
      }
    }
  }

  if (!(await check())) {
    return paused
  }

  if ((await observe())?.uid !== uid) {
    return { error: '无法核对微博登录账号，未导入本次通知', login_signal: 'unreadable' }
  }

  if (!Object.keys(groups).length) {
    await context.logLoginCheck?.('during', 'logged_in')

    if (missing.length === 1 && missing[0] === '新增关注') {
      return { error: '当前微博消息页未找到「新增关注」入口，请在微博查看粉丝列表' }
    }

    return { error: '未能读取微博通知（' + missing.join('、') + '），请到「运营平台」查看微博消息页' }
  }

  return { notification_platform: 'weibo', platform_identity: uid, groups, missing }
}

async function readTab(
  observe: (label: string, select: boolean, uid: string) => Promise<Observation>,
  label: string,
  uid: string,
  context: BrowserExecution,
  sleep: (ms: number) => Promise<unknown>,
  recover: () => Promise<void>
) {
  let scans = 0
  let clicked = false
  let previous: string | undefined

  // Wait for two identical reads after the tab switch so stale rows aren't imported.
  return waitForRead(
    async () => {
      const state = await observe(label, !clicked, uid)

      if (state && (state.uid !== uid || state.navigate || state.unavailable)) {
        return state
      }

      if (context.strategy && state?.uid === uid && !state.items && !state.switched && ++scans === 4) {
        await recover()
        clicked = true
      }

      if (state?.switched) {
        clicked = true
      }

      const current = JSON.stringify(state?.items)
      const stable = state?.items && current === previous
      previous = current

      return stable ? state : null
    },
    Boolean,
    15000,
    true,
    sleep,
    context,
    `notifications-${label}`
  )
}
