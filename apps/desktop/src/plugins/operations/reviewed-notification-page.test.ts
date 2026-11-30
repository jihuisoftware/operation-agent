import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { readNotificationRow } from './notification-page'
import { reviewedRow, type ReviewTarget } from './reviewed-notification-page'

const task: ReviewTarget = {
  platform: 'xiaohongshu',
  account: 'me',
  source: 'reply',
  key: 'c',
  target: 'c',
  reply: '谢谢你'
}
const read = (phase: 'observe' | 'commit', account = 'me') =>
  reviewedRow(task, 'like', phase, readNotificationRow, () => account)
beforeEach(() => {
  vi.stubGlobal('location', new URL('https://www.xiaohongshu.com/notification'))
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{}] as unknown as DOMRectList)
  document.body.innerHTML =
    '<div class="tabs-content-container"><div class="container" data-comment-id="c"><div class="user-info"><a href="/user/profile/u">甲</a></div><div class="interaction-hint"><span>评论了你的笔记</span></div><button aria-label="点赞" aria-pressed="false"></button></div></div>'
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

it('checks a like on the exact notification and never toggles off an existing like', async () => {
  const control = document.querySelector('button')!
  const click = vi.fn(() => control.setAttribute('aria-pressed', 'true'))
  control.onclick = click
  expect(await read('observe')).toBe(false)
  expect(click).not.toHaveBeenCalled()
  await read('commit')
  expect(await read('observe')).toBe(true)
  await read('commit')
  expect(click).toHaveBeenCalledTimes(1)
})

it('rejects ambiguous or wrong-account notifications before interacting', async () => {
  const click = vi.fn()
  document.querySelector('button')!.onclick = click
  await expect(read('commit', 'other')).rejects.toThrow('账号')
  document.querySelector('.tabs-content-container')!.append(document.querySelector('.container')!.cloneNode(true))
  await expect(read('commit')).rejects.toThrow('唯一')
  expect(click).not.toHaveBeenCalled()
})
