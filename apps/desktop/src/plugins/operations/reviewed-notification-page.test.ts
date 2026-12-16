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

it('distinguishes explicit negative, unknown and confirmed like evidence without clicking', async () => {
  const button = document.querySelector('button')!
  button.className = 'action-like'
  button.removeAttribute('aria-label')
  button.removeAttribute('aria-pressed')
  const click = vi.fn()
  button.onclick = click
  const verify = () => reviewedRow(task, 'like', 'verify', readNotificationRow, () => 'me')
  expect(await verify()).toBeNull()
  button.innerHTML = '<svg class="like-icon"><use href="#like_b"/></svg>'
  expect(await verify()).toBe(false)
  button.querySelector('use')!.setAttribute('href', '#liked')
  expect(await verify()).toBe(true)
  expect(await reviewedRow(task, 'reply', 'verify', readNotificationRow, () => 'me')).toBeNull()
  expect(click).not.toHaveBeenCalled()
})

it('clicks the XHS heart wrapper that owns the toggle and leaves a confirmed like alone', async () => {
  document.querySelector('button')!.outerHTML = '<div class="actions"><div class="action-like"><span class="like-wrapper"><svg class="like-icon"><use href="#like_b"/></svg></span></div></div>'
  const heart = document.querySelector<HTMLElement>('.like-wrapper')!
  const click = vi.fn(() => heart.querySelector('use')!.setAttribute('href', '#liked'))
  heart.onclick = click
  await read('commit')
  expect(await read('observe')).toBe(true)
  await read('commit')
  expect(click).toHaveBeenCalledTimes(1)
})

it('matches either recorded rendering of one reply and rejects two visible matches', async () => {
  const row = document.querySelector<HTMLElement>('.container')!
  delete row.dataset.commentId
  row.insertAdjacentHTML('beforeend', '<span class="interaction-content">好玩</span><span class="quote-info">原文</span>')
  const plain = readNotificationRow(row, 'reply')!.id
  row.querySelector('.interaction-content')!.textContent = '好玩[皱眉R]'
  const marked = readNotificationRow(row, 'reply')!.id
  const target = { ...task, key: plain, aliases: [marked] }
  const observe = () => reviewedRow(target, 'like', 'observe', readNotificationRow, () => 'me')
  await expect(observe()).resolves.toBe(false)
  row.after(row.cloneNode(true))
  row.querySelector('.interaction-content')!.textContent = '好玩'
  await expect(observe()).rejects.toThrow('唯一')
})
