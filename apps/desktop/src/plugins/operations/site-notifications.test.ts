import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { bilibiliRows } from './bilibili-notifications'
import { notificationPage } from './browser-command'
import { BrowserExecution } from './browser-execution'
import { receiveSite, siteRows } from './site-notifications'
import type { Api, BrowserCommand, Guest } from './types'
import { inspectSurface } from './web-automation/controls'
import { strategyFor } from './web-automation/engine'

const site = 'manual-' + 'b'.repeat(32)
const origin = 'https://platform.example'
const url = origin + '/user/home'

const command: BrowserCommand = {
  id: 'read',
  kind: 'account',
  intent: 'notifications.read',
  web_method: 'hybrid',
  expires: Date.now() / 1000 + 90,
  payload: {
    readonly_inventory: 'site_notifications',
    platform: site,
    expected_identity: 'me',
    site_origin: origin,
    policy_version: 2,
    notification_sources: ['reply']
  }
}

beforeEach(() => {
  vi.stubGlobal('location', new URL(url))
  vi.spyOn(HTMLElement.prototype, 'getClientRects').mockReturnValue([
    new DOMRect(10, 10, 60, 30)
  ] as unknown as DOMRectList)
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(10, 10, 60, 30))
})
afterEach(() => {
  document.body.innerHTML = ''
  Reflect.deleteProperty(document, 'elementFromPoint')
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
it('通用通知只提取目标栏目，私信、没有明确编号的动态和非本平台页面不导入', () => {
  document.body.innerHTML =
    '<main><li data-id="feed">评论</li></main><section class="notification-list"><div data-notification-id="one">评论了你</div><li data-id="secret">私信：评论</li><li data-id="other">点赞</li><li>评论了你</li></section>'
  expect(siteRows(origin, ['reply']).groups).toEqual({ reply: [expect.objectContaining({ id: 'one' })] })
  expect(() => siteRows('https://other.example', ['reply'])).toThrow()
})
it.each([origin, origin + ':443'])('已登录的自定义网站用本平台窗口完成混合定位并核实通知后才学习 %s', async siteOrigin => {
  const request = { ...command, payload: { ...command.payload, site_origin: siteOrigin } }
  expect(notificationPage(command)).toBe(site)

  const api = vi.fn(async (path: string, body?: Record<string, unknown>) => {
    if (path === '/policy') {
      return { policy: { enabled: true, publish_method: 'hybrid' }, version: 2 }
    }

    if (path === '/worker/site-check') {
      return { ok: body?.identity === 'me' && body?.platform === site }
    }

    if (path === '/worker/web-resolve') {
      return { index: body?.local, method: 'dom', ticket: 't' }
    }

    if (path === '/worker/web-observe') {
      return { saved: true }
    }

    throw Error(path)
  })

  document.body.innerHTML = '<header><a href="' + origin + '/u/me">个人主页</a><button>通知中心</button></header>'
  const button = document.querySelector('button')!
  Object.defineProperty(document, 'elementFromPoint', { configurable: true, value: () => button })

  const guest = Object.assign(document.createElement('webview'), {
    getURL: () => url,
    getZoomFactor: () => 1,
    executeJavaScript: async (code: string) => (0, eval)(code),
    sendInputEvent: vi.fn(async (event: { type: string }) => {
      if (event.type === 'mouseUp') {
        document.body.insertAdjacentHTML(
          'beforeend',
          '<section data-notification-list><div data-notification-id="a" data-type="reply">收到一条评论</div></section>'
        )
      }
    })
  }) as unknown as Guest

  document.body.append(guest)
  const execution = new BrowserExecution(request, guest)
  execution.strategy = strategyFor(request, execution, api as Api, 'desk')

  try {
    const result = await receiveSite(request, guest, api as Api, execution, async () => {}, 'desk')
    expect(result.groups.reply).toHaveLength(1)
    expect(api).toHaveBeenCalledWith(
      '/worker/web-observe',
      expect.objectContaining({ ok: true, site, task: 'notifications' })
    )
    expect(guest.sendInputEvent).toHaveBeenCalledTimes(3)
  } finally {
    execution.finish()
  }
})

it('仅允许明确的 B 站通知目标跨到官方消息子域名', () => {
  const home = 'https://www.bilibili.com/'
  vi.stubGlobal('location', new URL(home))
  document.body.innerHTML =
    '<nav><a href="https://message.bilibili.com/#/reply">消息</a><a href="https://message.bilibili.com/#/whisper">消息</a><a href="https://another.example/notice">通知中心</a></nav>'
  expect(inspectSurface({ url: home, kind: 'inbox' })).toMatchObject({
    controls: [{ path: 'https://message.bilibili.com/#/reply' }]
  })
})

function biliWindow(sources: string[], switchAccount = false, delayed = false) {
  const home = 'https://www.bilibili.com/'

  const header = (uid: string) =>
    `<div class="bili-header__bar"><a class="header-entry-mini" href="https://space.bilibili.com/${uid}">头像</a></div>`

  vi.stubGlobal('location', new URL(home))
  document.body.innerHTML = header('123') + '<a href="https://message.bilibili.com/#/whisper">消息</a>'

  const loadURL = vi.fn(async (href: string) => {
    vi.stubGlobal('location', new URL(href))
    const tab = location.hash.slice(2)
    document.body.innerHTML =
      header(switchAccount ? '456' : '123') +
      '<div class="chat-list"><li data-notification-id="private">评论了你</li></div>' +
      (tab === 'at'
        ? '<div class="at-emtpy"><div class="message-empty"></div></div>'
        : `<div class="${tab}-list"><div class="interaction-item">
          <a class="interaction-item__uname" href="https://space.bilibili.com/987">小明</a>
          <div class="interaction-item__action">${tab === 'reply' ? '回复了我的评论' : '赞了我的视频'}</div>
          <div class="interaction-item__msg">你好</div><div class="interaction-item__time">2026年1月2日 12:30</div>
          <div class="interaction-item__btn">删除</div>
        </div></div>`)

    if (delayed) {
      document.querySelector('.love-list')?.setAttribute('hidden', '')
    }

    document.body.append(guest)
    guest.dispatchEvent(new Event('did-stop-loading'))
  })

  const guest = Object.assign(document.createElement('webview'), {
    getURL: () => location.href,
    loadURL,
    executeJavaScript: async (code: string) => (0, eval)(code)
  }) as unknown as Guest

  document.body.append(guest)

  const job = {
    ...command,
    payload: {
      ...command.payload,
      platform: 'bilibili',
      expected_identity: '123',
      site_origin: new URL(home).origin,
      notification_sources: sources
    }
  }

  const execution = new BrowserExecution(job, guest)

  const api = vi.fn(async (path: string) => {
    if (path === '/policy') {
      return { policy: { enabled: true, publish_method: 'hybrid' }, version: 2 }
    }

    if (path === '/worker/web-resolve') {
      document.querySelector('.love-list')?.removeAttribute('hidden')

      return { index: 0, method: 'model', ticket: 'bili' }
    }

    return { ok: true }
  })

  execution.strategy = strategyFor(job, execution, api as Api, 'desk')

  return {
    loadURL,
    api,
    receive: () =>
      receiveSite(job, guest, api as Api, execution, async () => {}, 'desk').finally(() => execution.finish())
  }
}

it('B 站首页没有可用入口时只打开授权的互动栏目，读取真实列表结构并排除私信和按钮', async () => {
  const { loadURL, receive } = biliWindow(['reply', 'reaction', 'follow'])
  const { groups } = await receive()
  expect(loadURL.mock.calls.map(([url]) => url)).toEqual(
    ['reply', 'at', 'love'].map(tab => 'https://message.bilibili.com/#/' + tab)
  )
  expect(groups).toEqual({
    reply: [expect.objectContaining({ text: '小明 · 回复了我的评论 · 你好', time_absolute: '2026-01-02 12:30' })],
    reaction: [expect.objectContaining({ text: '小明 · 赞了我的视频 · 你好' })]
  })
})

it('B 站只接收赞时不打开评论栏目，导航后换号立即停止', async () => {
  const { loadURL, receive } = biliWindow(['reaction'], true)
  await expect(receive()).rejects.toThrow('账号发生变化')
  expect(loadURL.mock.calls).toEqual([['https://message.bilibili.com/#/love']])
})

it('B 站切换栏目时区分未加载和已确认为空，拒绝读取私信路由', () => {
  vi.stubGlobal('location', new URL('https://message.bilibili.com/#/at'))
  document.body.innerHTML = '<div class="reply-empty"><div class="message-empty"></div></div>'
  expect(bilibiliRows('at')).toBeNull()
  document.body.innerHTML = '<div class="at-emtpy"><div class="message-empty"></div></div>'
  expect(bilibiliRows('at')).toEqual([])
  vi.stubGlobal('location', new URL('https://message.bilibili.com/#/whisper'))
  expect(() => bilibiliRows('at')).toThrow('通知栏目已变化')
})

it('B 站同一条提及跨天重复读取时使用相同标识，不导入没有账号和编号的条目', () => {
  vi.stubGlobal('location', new URL('https://message.bilibili.com/#/at'))
  const now = new Date()

  const row = (name: string, label: string) => `<div class="interaction-item">
    <a class="interaction-item__uname" href="${name}">小明</a>
    <div class="interaction-item__action">在评论中@了我</div>
    <div class="interaction-item__time">${label} 09:30</div></div>`

  const render = (day: string) => {
    document.body.innerHTML =
      '<div class="at-list">' +
      row('https://space.bilibili.com/123', day).repeat(2) +
      row('https://example.org/123', day) +
      '</div>'

    return bilibiliRows('at')
  }

  const today = render('今天')
  expect(today).toHaveLength(1)
  const dated = render(`${now.getFullYear()}年${now.getMonth() + 1}月${now.getDate()}日`)
  expect(dated?.[0].id).toBe(today?.[0].id)
})

it('B 站专用接收在列表不可见时进入统一恢复，重新核实到真实条目后才记住结果', async () => {
  const { receive, api, loadURL } = biliWindow(['reaction'], false, true)
  const { groups } = await receive()
  expect(groups.reaction).toHaveLength(1)
  expect(loadURL).toHaveBeenCalledTimes(1)
  expect(api).toHaveBeenCalledWith(
    '/worker/web-resolve',
    expect.objectContaining({ site: 'bilibili', task: 'recovery' })
  )
  expect(api).toHaveBeenCalledWith('/worker/web-observe', expect.objectContaining({ ticket: 'bili', ok: true }))
})
