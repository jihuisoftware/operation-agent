import type { BrowserExecution } from './browser-execution'
import { BrowserReadinessError } from './browser-wait'
import { type notificationPage, waitForNotifications } from './notification-page'
import type { Api } from './types'

interface NotificationSession {
  account: string
  commandId: string
  worker: string
  api: Api
  execution: BrowserExecution
  sleep?: (ms: number) => Promise<unknown>
  open: (reload: boolean) => Promise<void>
  check: () => Promise<void>
  run: (script: string) => Promise<ReturnType<typeof notificationPage>>
}

const titles = { reply: '评论和 @', reaction: '赞和收藏', follow: '新增关注' }
type Source = keyof typeof titles

function validSources(value: unknown): value is Source[] {
  return Array.isArray(value) && value.length > 0 && new Set(value).size === value.length &&
    value.every(source => typeof source === 'string' && Object.hasOwn(titles, source))
}

async function readTab(source: Source, session: NotificationSession) {
  const { run, execution, sleep } = session
  let reloaded = false
  for (;;) {
    await session.check()
    try {
      return await waitForNotifications(source, run, execution, sleep, 30000, {identity:session.account,check:session.check})
    } catch (error) {
      execution.assert()
      if (!(error instanceof BrowserReadinessError) || error.code !== 'PAGE_NOT_READY') { throw error }
      await session.check()
      if (reloaded) { return error }
      await session.open(true)
      reloaded = true
    }
  }
}

export async function receiveXhs(sources: unknown, session: NotificationSession) {
  if (!validSources(sources)) { throw new Error('小红书通知来源无效') }
  const { api, account, commandId, worker } = session
  const counts: Partial<Record<Source, number>> = {}
  const failures: Partial<Record<Source, string>> = {}
  await session.open(false)
  for (const source of sources) {
    const items = await readTab(source, session)
    if (items instanceof BrowserReadinessError) {
      failures[source] = items.message
      continue
    }
    await session.check()
    const saved = await api<{ count: number }>('/worker/notification-items', {
      id: commandId, worker, account_id: account, source, items
    })
    if (saved.count !== items.length) { throw new Error(`小红书「${titles[source]}」接收结果未确认`) }
    counts[source] = saved.count
  }
  if (!Object.keys(counts).length) { throw new BrowserReadinessError(Object.values(failures).join('；')) }
  return { account_id: account, notification_counts: counts, failures }
}
