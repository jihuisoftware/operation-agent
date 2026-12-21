import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { readNotificationRow } from './notification-row'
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

it.each(['exact','missing','wrong_author','wrong_parent','nested','other_comment','quote','duplicate','hidden','busy','changed'])(
  'only confirms a unique matching account reply on a phone check with %s evidence', async kind => {
    const root = document.querySelector<HTMLElement>('.container')!
    root.setAttribute('note-id','post')
    root.insertAdjacentHTML('beforeend','<div class="interaction-content">提问</div>')
    const original = readNotificationRow(root,'reply')!
    const target = {...task,post:'post',original:{sender:original.sender_id,text:original.text,content:original.content}}
    const reply = document.createElement('div')
    reply.className = 'my-reply'
    reply.textContent = task.reply
    reply.dataset.authorId = 'me'
    root.append(reply)

    if (kind === 'missing') {delete reply.dataset.authorId}

    if (kind === 'wrong_author') {reply.dataset.authorId = 'other'}

    if (kind === 'wrong_parent') {reply.dataset.replyToId = 'other'}

    if (kind === 'nested' || kind === 'other_comment') {
      const group = document.createElement('div')

      if (kind === 'nested') {group.dataset.replyToId = 'other'}
      else {group.dataset.commentId = 'other'}

      root.append(group)
      group.append(reply)
    }

    if (kind === 'quote') {reply.className = 'quote-info'}

    if (kind === 'duplicate') {root.append(reply.cloneNode(true))}

    if (kind === 'hidden') {reply.style.opacity = '0'}

    if (kind === 'busy') {root.setAttribute('aria-busy','true')}

    if (kind === 'changed') {root.querySelector('a')!.href = '/user/profile/other'}

    expect(await reviewedRow(target,'reply','verify',readNotificationRow, () => 'me')).toBe(kind === 'exact' ? true : null)
    await expect(reviewedRow(target,'reply','commit',readNotificationRow, () => 'me')).rejects.toThrow(/核对/)
  })

it('matches a phone-entered reply only by its event-specific digest and never falls back to the proposal', async () => {
  const row = document.querySelector<HTMLElement>('.container')!
  row.setAttribute('note-id','post')
  row.insertAdjacentHTML('beforeend','<div class="interaction-content">提问</div><p data-author-id="me" class="my-reply">改写的回复</p>')
  const original = readNotificationRow(row,'reply')!
  const salt = 'e'.repeat(64)
  const bytes = new TextEncoder().encode(salt + '\n改写的回复')
  const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)), b=>b.toString(16).padStart(2,'0')).join('')
  const target = {...task,post:'post',reply:'',edited:{salt,digest},original:{sender:original.sender_id,text:original.text,content:original.content}}
  const readReply = () => reviewedRow(target,'reply','verify',readNotificationRow,()=>'me')
  expect(await readReply()).toBe(true)
  target.edited.salt = 'a'.repeat(64)
  expect(await readReply()).toBeNull()
  target.edited.salt = salt
  const hash = crypto.subtle.digest.bind(crypto.subtle)
  vi.spyOn(crypto.subtle,'digest').mockImplementationOnce(async (algorithm, data) => {
    const originalNode = row.querySelector('p')!
    originalNode.replaceWith(originalNode.cloneNode(true))

    return hash(algorithm,data)
  })
  expect(await readReply()).toBeNull()
  row.querySelector('p')!.textContent = task.reply
  expect(await readReply()).toBeNull()
})

it('requires both native comment id and original post before acting on a shared row', async () => {
  const row = document.querySelector<HTMLElement>('.container')!
  row.setAttribute('note-id', 'post')
  expect(readNotificationRow(row, 'reply')).toMatchObject({ comment_id: 'c', note_id: 'post' })
  const click = vi.fn()
  document.querySelector('button')!.onclick = click
  const run = () => reviewedRow({ ...task, post: 'post' }, 'like', 'commit', readNotificationRow, () => 'me')
  row.setAttribute('note-id', 'different')
  await expect(run()).rejects.toThrow(/定位/)
  row.setAttribute('note-id', 'post')
  delete row.dataset.commentId
  row.dataset.notificationId = 'c'
  expect(readNotificationRow(row, 'reply')?.comment_id).toBeUndefined()
  await expect(run()).rejects.toThrow(/定位/)
  expect(click).not.toHaveBeenCalled()
})

it('does not send when the editor switches the original post during input', async () => {
  const row = document.querySelector<HTMLElement>('.container')!
  row.setAttribute('note-id', 'post')
  row.insertAdjacentHTML('beforeend', '<textarea></textarea><button class="send-btn">发送</button>')
  const click = vi.fn()
  row.querySelector<HTMLButtonElement>('.send-btn')!.onclick = click
  row.querySelector('textarea')!.oninput = () => row.setAttribute('note-id', 'replaced')
  await expect(reviewedRow({ ...task, post: 'post' }, 'reply', 'commit', readNotificationRow, () => 'me')).rejects.toThrow(/目标/)
  expect(click).not.toHaveBeenCalled()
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
