import { afterEach, expect, it, vi } from 'vitest'

import { runBrowserCommand } from './browser-command'
import type { Api, BrowserCommand, Guest } from './types'

afterEach(() => {
  document.body.innerHTML = ''
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

function inbox(expected = '123', switchAccount = false) {
  vi.useFakeTimers()
  vi.spyOn(HTMLElement.prototype, 'getClientRects').mockReturnValue([new DOMRect()] as unknown as DOMRectList)
  const guest = document.createElement('webview') as Guest

  const command: BrowserCommand = {
    id: 'sync',
    kind: 'account',
    expires: Date.now() / 1000 + 300,
    payload: {
      readonly_inventory: 'weibo_notifications',
      expected_uid: expected,
      policy_version: 7,
      run_epoch: 1,
      notification_sources: ['reply', 'reaction', 'follow']
    }
  }

  const policy = {
    enabled: true,
    notification_platforms: ['weibo'],
    modules: { dm: true, follow: true },
    receive: { reply: true, follow: true },
    receive_reactions: true
  }

  const state = { version: 7, run_epoch: 1, policy }
  const api = vi.fn(async () => state)
  const clicks: string[] = []
  guest.getURL = () => location.href
  guest.loadURL = vi.fn(async (url: string) => {
    vi.stubGlobal('location', new URL(url))
    document.body.innerHTML = `
      <header><a href="https://weibo.com/u/123">我</a></header>
      <nav><button role="tab" aria-selected="true">评论</button><button role="tab">@我的</button><button role="tab">新增关注</button></nav>
      <main><article data-id="1">评论内容<time datetime="2026-12-16">昨天</time><a href="https://weibo.com/like">赞</a></article></main>`
    const main = document.querySelector('main')!

    for (const button of document.querySelectorAll('button')) {
      button.onclick = () => {
        clicks.push(button.textContent!)
        document.querySelector('[aria-selected]')?.removeAttribute('aria-selected')
        button.setAttribute('aria-selected', 'true')

        if (switchAccount) {
          document.querySelector('header a')!.setAttribute('href', 'https://weibo.com/u/456')
        }

        main.innerHTML =
          clicks.length === 1 ? '<article data-id="2">有人提到我</article>' : '<div role="status">暂无关注</div>'
      }
    }

    guest.dispatchEvent(new Event('dom-ready'))
  })
  guest.executeJavaScript = async code => (0, eval)(code)

  const run = () =>
    runBrowserCommand(
      command,
      guest,
      api as unknown as Api,
      'desktop',
      { current: { pending: null } },
      async ms => vi.advanceTimersByTime(ms),
      vi.fn(),
      () => true
    )

  return { run, api, guest, clicks, policy, state,command }
}

it('reads only verified Weibo tabs and reports missing categories separately from empty lists', async () => {
  const { run, api, guest, clicks } = inbox()
  const result = await run()
  expect(result).toMatchObject({
    notification_platform: 'weibo',
    platform_identity: '123',
    missing: ['赞'],
    groups: {
      reply: [{ time_absolute: '2026-12-16', id: JSON.stringify(['评论', '1']) }, { text: '有人提到我' }],
      follow: []
    }
  })
  expect(clicks).toEqual(['@我的', '新增关注'])
  expect(guest.loadURL).toHaveBeenCalledWith('https://weibo.com/comment/inbox')
  expect(api).toHaveBeenCalledWith('/worker/ack', { id: 'sync', worker: 'desktop', result })
})

it.each([
  ['456', false],
  ['123', true]
] as const)('rejects wrong or changing Weibo identity %s', async (uid, change) => {
  const { run, clicks } = inbox(uid, change)
  const result = await run()
  expect(result.error).toMatch(/账号/)
  expect(result.groups).toBeUndefined()
  expect(clicks).toHaveLength(change ? 1 : 0)
})

it('stops before navigation when a requested source has been disabled', async () => {
  const { run, guest, policy } = inbox()
  policy.receive.follow = false
  expect((await run()).error).toMatch(/规则/)
  expect(guest.loadURL).not.toHaveBeenCalled()
})

it('discards already read notifications when the business restarts during a sync', async () => {
  const { run, guest, state } = inbox()
  const read = guest.executeJavaScript

  guest.executeJavaScript = async code => {
    const result = await read(code)

    if (result?.items) {
      state.run_epoch = 2
    }

    return result
  }

  const result = await run()
  expect(result.error).toMatch(/暂停/)
  expect(result.groups).toBeUndefined()
})

it('reads icon-prefixed inbox links, plain empty states and dated likes without opening private messages', async () => {
  const { run, guest } = inbox()
  const visits: string[] = []

  const pages: Record<string, string> = {
    '/comment/inbox': '<div>收到的评论</div><div>发出的评论</div><div><img>暂无内容</div>',
    '/at/weibo': '<div>@我的微博</div><div>@我的评论</div><div><img>暂无数据</div>',
    '/like/inbox': ['1234', '5678']
      .map(
        id => `<div><div><a href="https://weibo.com/u/${id}">用户</a><a>2023-9-23</a></div>
      <div>赞了这条微博</div><a href="https://weibo.com/123/post">原文</a></div>`
      )
      .join('')
  }

  guest.loadURL = async url => {
    const target = new URL(url)
    visits.push(target.pathname)
    vi.stubGlobal('location', target)
    document.body.innerHTML = `
      <header><a href="https://weibo.com/at/weibo">消息</a><a href="https://weibo.com/u/123">我</a></header>
      <div><div><h2>消息</h2><div>
        <a href="https://weibo.com/at/weibo">\ue076 @我的</a>
        <a href="https://weibo.com/comment/inbox">\ue077 评论</a>
        <a href="https://weibo.com/like/inbox">\ue078 赞</a>
        <a href="https://api.weibo.com/chat">\ue079 私信 54</a>
      </div></div><div>${pages[target.pathname]}</div></div>`
    guest.dispatchEvent(new Event('dom-ready'))
  }

  const result = await run()
  expect(result).toMatchObject({
    platform_identity: '123',
    groups: { reply: [], reaction: [{ time_absolute: '2023-09-23' }, { time_absolute: '2023-09-23' }] },
    missing: ['新增关注']
  })
  expect(result.groups.reaction[0].id).not.toBe(result.groups.reaction[1].id)
  expect(visits).toEqual(['/comment/inbox', '/at/weibo', '/like/inbox'])
})

it('混合模式使用改版页签，复查同一 UID 和稳定列表后才保存经验', async () => {
  const { run, guest, api, policy, state, command } = inbox()
  // The fake clock advances on worker sleeps. Deliver compositor frames independently.
  vi.stubGlobal('requestAnimationFrame', (frame: FrameRequestCallback) => {
    queueMicrotask(() => frame(performance.now()))

    return 1
  })
  command.web_method = 'hybrid'
  command.payload.notification_sources = ['reaction']
  Object.assign(policy, { publish_method: 'hybrid' })
  Object.defineProperty(guest, 'isConnected', { value: true })
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(10, 10, 40, 25))
  guest.getZoomFactor = () => 1
  guest.loadURL = vi.fn(async (url: string) => {
    vi.stubGlobal('location', new URL(url))
    document.body.innerHTML =
      '<header><a href="https://weibo.com/u/123">我</a></header><nav><button role="tab" aria-selected="false">点赞通知</button></nav><main></main>'
    guest.dispatchEvent(new Event('dom-ready'))
  })
  const hit = vi.fn(() => document.querySelector('button'))
  Object.defineProperty(document, 'elementFromPoint', { value: hit, configurable: true })
  guest.sendInputEvent = vi.fn(async e => {
    if (e.type === 'mouseUp') {
      document.querySelector('button')!.setAttribute('aria-selected', 'true')
      document.querySelector('main')!.innerHTML = '<article data-id="2">点赞内容</article>'
    }
  })
  const record = vi.fn()
  api.mockImplementation((async (path: string, body?: any) => {
    if (path === '/worker/web-resolve') {
      expect(body.local).toBe(0)
      expect(body.site).toBe('weibo')

      return { index: 0, method: 'dom', ticket: 'proof' }
    }

    if (path === '/worker/web-observe') {record(body)}

    return state
  }) as never)

  try {
    const result = await run()
    expect(result).toMatchObject({
      notification_platform: 'weibo',
      platform_identity: '123',
      groups: { reaction: [{ text: '点赞内容' }] }
    })
    expect(record).toHaveBeenCalledWith(expect.objectContaining({ ok: true, ticket: 'proof' }))
    expect(guest.sendInputEvent).toHaveBeenCalledTimes(3)
  } finally {
    Reflect.deleteProperty(document, 'elementFromPoint')
  }
})
