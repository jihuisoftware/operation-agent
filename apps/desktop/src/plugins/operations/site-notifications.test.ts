import { afterEach, beforeEach, expect, it, vi } from 'vitest'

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
it('已登录的自定义网站用本平台窗口完成混合定位并核实通知后才学习', async () => {
  expect(notificationPage(command)).toBe(site)

  const api = vi.fn(async (path: string, body?: Record<string, unknown>) => {
    if (path === '/policy') {return { policy: { enabled: true, publish_method: 'hybrid' }, version: 2 }}

    if (path === '/worker/site-check') {return { ok: body?.identity === 'me' && body?.platform === site }}

    if (path === '/worker/web-resolve') {return { index: body?.local, method: 'dom', ticket: 't' }}

    if (path === '/worker/web-observe') {return { saved: true }}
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
      if (event.type === 'mouseUp')
        {document.body.insertAdjacentHTML(
          'beforeend',
          '<section data-notification-list><div data-notification-id="a" data-type="reply">收到一条评论</div></section>'
        )}
    })
  }) as unknown as Guest

  document.body.append(guest)
  const execution = new BrowserExecution(command, guest)
  execution.strategy = strategyFor(command, execution, api as Api, 'desk')

  try {
    const result = await receiveSite(command, guest, api as Api, execution, async () => {}, 'desk')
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
