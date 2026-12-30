import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { inspectLoginPage } from './login-page'
import { siteReplyPage } from './site-delivery'
import { inspectSiteLogin } from './site-login'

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
