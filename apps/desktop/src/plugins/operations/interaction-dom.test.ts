import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { xhsPage } from './page'
import { xhsReady } from './page-ready'

beforeEach(() => {
  vi.stubGlobal('location', new URL('https://www.xiaohongshu.com/user/profile/me'))
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(10)
})
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); document.body.innerHTML = '' })

it('recognizes a follower profile link and mutual-follow button without synthetic data attributes', () => {
  document.body.innerHTML = '<div role="dialog"><h2>粉丝</h2><div><a href="https://www.xiaohongshu.com/user/profile/fan">关注者</a><button>互相关注</button></div></div>'
  expect(xhsReady({ phase: 'inventory', payload: { kind: 'follow' } }).ready).toBe(true)
  const result = xhsPage({ operation: 'inventory', payload: { kind: 'follow' } }) as { items: Record<string, unknown>[] }
  expect(result.items).toEqual([expect.objectContaining({ id: 'fan', follows_me: true, already_following: true })])
})

it('opens only the selected real search card and preserves its signed link', () => {
  vi.stubGlobal('location', new URL('https://www.xiaohongshu.com/search_result?keyword=test'))
  document.body.innerHTML = '<section class="note-item"><a href="https://www.xiaohongshu.com/explore/one">封面</a><a id="signed" href="https://www.xiaohongshu.com/explore/one?xsec_token=kept">正文</a></section><section class="note-item"><a href="https://www.xiaohongshu.com/explore/two">其他笔记</a></section>'
  const clicked = vi.fn((event: Event) => event.preventDefault())
  document.querySelector('#signed')!.addEventListener('click', clicked)
  const result = xhsPage({ operation: 'inventory', payload: { kind: 'comment' } }) as { items: { id: string; url: string }[] }
  expect(result.items[0].url).toContain('xsec_token=kept')
  xhsPage({ operation: 'open-note', payload: { kind: 'comment', target: 'note:one' } })
  expect(clicked).toHaveBeenCalledOnce()
})

it('keeps blank notifications unconfirmed and rejects a different note before writing', () => {
  document.body.innerHTML = '<nav>评论和@ 赞和收藏 新增关注</nav>'
  expect(xhsReady({ phase: 'inventory', payload: { kind: 'reply' } }).ready).toBe(false)
  vi.stubGlobal('location', new URL('https://www.xiaohongshu.com/explore/other'))
  document.body.innerHTML = '<div id="detail-desc">其他笔记</div><textarea></textarea><button>发送</button>'
  expect(xhsReady({ phase: 'interaction', payload: { kind: 'comment', target: 'note:wanted' } }).ready).toBe(false)
  expect(() => xhsPage({ operation: 'prepare-interaction', payload: { kind: 'comment', target: 'note:wanted', text: '内容' } })).toThrow('目标不一致')
})

it('opens the messages navigation row with an unread badge, without clicking notifications', () => {
  document.body.innerHTML = '<nav><a href="/notification">6 通知</a><ul><li role="button"><span>2</span><span>消息</span></li></ul></nav>'
  const click = vi.fn()
  document.querySelector('li')!.addEventListener('click', click)
  expect(xhsPage({ operation: 'open-messages', payload: { kind: 'dm' } })).toEqual({ opened: true })
  expect(click).toHaveBeenCalledOnce()
})

it('refuses ambiguous DM entries and excludes an external or notification link wrapped in a navigation item', () => {
  document.body.innerHTML = '<nav><ul><li><a href="/notification">2 消息</a></li><li><a href="https://example.org/">消息</a></li><li>3 私信</li><li>消息 99+</li></ul></nav>'
  const click = vi.fn()
  document.querySelector('nav')!.addEventListener('click', click)
  expect(xhsPage({ operation: 'open-messages', payload: { kind: 'dm' } })).toMatchObject({ opened: false, reason: expect.stringContaining('2 个') })
  expect(click).not.toHaveBeenCalled()
})

it('requires exactly one matching outgoing reply in the original private conversation', () => {
  document.body.innerHTML = '<div data-conversation-id="a"><p data-message-id="m1" data-direction="incoming">能带狗吗</p><button>发送</button></div><div data-conversation-id="b"><p data-message-id="m2" data-direction="outgoing" data-reply-to="m1">可以呀</p></div>'
  const panel=document.querySelector('div')!
  const click=vi.fn()
  document.querySelector('button')!.addEventListener('click',click)
  const payload={kind:'dm',item:{thread_id:'a',text:'能带狗吗'},text:'可以呀',target:'m1'}
  const verify=()=>xhsPage({operation:'verify-direct-reply',payload})
  expect(verify()).toMatchObject({state:'unknown'})
  panel.insertAdjacentHTML('beforeend','<p data-message-id="m3" data-direction="outgoing" data-reply-to="m1">可以呀</p>')
  expect(verify()).toMatchObject({state:'confirmed'})
  panel.insertAdjacentHTML('beforeend','<p data-message-id="m4" data-direction="outgoing" data-reply-to="m1">可以呀</p>')
  expect(verify()).toMatchObject({state:'unknown'})
  payload.item.thread_id='b'
  expect(verify).toThrow('无法核对私信会话')
  expect(click).not.toHaveBeenCalled()
})
