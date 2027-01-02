import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { BrowserExecution } from './browser-execution'
import { inspectLoginPage } from './login-page'
import { deliverSiteReply, siteReplyPage } from './site-delivery'
import { inspectSiteLogin } from './site-login'
import type { Api, BrowserCommand, Guest } from './types'

const target = {
  url: 'https://reader.example/notifications',
  site: 'manual-' + 'f'.repeat(32),
  native: 'n1',
  account: 'actor',
  comment: '几点开放？',
  text: '周六十点开放。'
}

const item =
  '<div data-notification-id="n1"><p data-comment-text>几点开放？</p>' +
  '<textarea aria-label="回复"></textarea><button type="button">发送回复</button></div>'

const click = vi.fn()

const step = (phase: 'locate' | 'commit' | 'verify', expiry = Date.now() + 5000) =>
  siteReplyPage(target, phase, expiry, inspectLoginPage, inspectSiteLogin)

beforeEach(() => {
  vi.stubGlobal('location', new URL(target.url))
  vi.spyOn(HTMLElement.prototype, 'getClientRects').mockReturnValue([
    new DOMRect(0, 0, 20, 20)
  ] as unknown as DOMRectList)
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
    return new DOMRect(this.tagName === 'BUTTON' ? 50 : 0, 0, 20, 20)
  })
  document.body.innerHTML = '<header><a href="https://reader.example/u/actor">我</a></header>' + item
  document.elementFromPoint = x => document.querySelector(x > 40 ? 'button' : 'textarea')
  document.addEventListener('click', click)
})
afterEach(() => {
  document.removeEventListener('click', click)
  Reflect.deleteProperty(document, 'elementFromPoint')
  document.body.innerHTML = ''
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  click.mockClear()
})

it.each(['duplicate', 'occupied', 'different', 'other', 'overlay', 'private', 'expired'])(
  '定位与提交之间发生变化时零提交 %s',
  async drift => {
    expect(await step('locate')).toBe('ready')

    if (drift === 'duplicate') {
      document.body.insertAdjacentHTML('beforeend', item)
    }

    if (drift === 'occupied') {
      document.querySelector('textarea')!.value = '未发出的手写草稿'
    }

    if (drift === 'different') {
      document.querySelector('p')!.textContent = '已改文'
    }

    if (drift === 'other') {
      document.querySelector('a')!.href = 'https://reader.example/u/other'
    }

    if (drift === 'overlay') {
      document.elementFromPoint = () => document.body
    }

    if (drift === 'private') {
      document.querySelector('div')!.dataset.private = 'true'
    }

    await expect(step('commit', drift === 'expired' ? 1 : undefined)).rejects.toThrow()
    expect(click).not.toHaveBeenCalled()
    expect(document.querySelector('textarea')!.value).toBe(drift === 'occupied' ? '未发出的手写草稿' : '')
  }
)

it('输入触发整行重绘时不会点击新按钮', async () => {
  document.querySelector('textarea')!.addEventListener('input', () => {
    document.querySelector('div')!.outerHTML = item
  })
  await expect(step('commit')).rejects.toThrow()
  expect(click).not.toHaveBeenCalled()
})

it.each(['https://reader.example:443', 'https://www.reader.example', 'https://reader.example:8443'])(
  '重新添加网站后的只读核对严格匹配来源，不输入不点击 %s', async origin => {
    document.querySelector('div')!.insertAdjacentHTML('beforeend',
      '<div data-reply-id="r1" data-author-id="actor"><p data-reply-text>周六十点开放。</p></div>')

    const guest = Object.assign(document.createElement('webview'), {
      getURL: () => target.url, executeJavaScript: async (code: string) => (0, eval)(code)
    }) as unknown as Guest

    document.body.append(guest)

    const command: BrowserCommand = {
      id: 'check', kind: 'message_review', intent: 'site.verify', expires: Date.now() / 1000 + 90,
      payload: { platform: target.site, origin, account_id: target.account, source: 'site_reply', kind: 'reply',
        site_delivery: { native: target.native, comment: target.comment }, verify_only: true, proposal: { reply: target.text } }
    }

    const execution = new BrowserExecution(command, guest)
    const api = vi.fn(async (_path: string, body?: Record<string, unknown>) => ({ ok: body?.submitting === false }))

    try {
      const result = deliverSiteReply(execution, api as Api, 'desk', async () => {})

      if (origin === 'https://reader.example:443') {
        await expect(result).resolves.toMatchObject({ state: 'confirmed', evidence: { reply_id: 'r1' } })
      } else {
        await expect(result).rejects.toThrow()
      }

      expect(api.mock.calls.every(([, body]) => body?.submitting === false)).toBe(true)
      expect(click).not.toHaveBeenCalled()
      expect(document.querySelector('textarea')!.value).toBe('')
    } finally {
      execution.finish()
    }
  }
)

it('核验只接受原评论下带独立编号且本人同文的回复', async () => {
  const row = document.querySelector('div')!
  row.insertAdjacentHTML(
    'beforeend',
    '<div data-reply-id="r1" data-author-id="other"><p data-reply-text>周六十点开放。</p></div>'
  )
  expect(await step('verify')).toBe('waiting')
  row.querySelector<HTMLElement>('[data-reply-id]')!.dataset.authorId = 'actor'
  expect(await step('verify')).toEqual({ reply_id: 'r1', author: 'actor', native: 'n1', text: target.text })
  expect(await step('commit')).toMatchObject({ reply_id: 'r1' })
  expect(click).not.toHaveBeenCalled()
})
