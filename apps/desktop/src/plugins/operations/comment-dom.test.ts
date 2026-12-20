import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { xhsPage } from './page'
import { xhsReady } from './page-ready'

const payload = { kind: 'comment', target: 'note:one', text: '批准的评论', account_id: 'me' }
const comment = (id: string, author = 'me') => `<div class="comment-item" data-comment-id="${id}"><a href="/user/profile/${author}">作者</a><div class="content">${payload.text}</div></div>`
const composer = '<div class="undertake-comment"><textarea class="comment-input"></textarea><div class="submit" aria-disabled="true">发送</div></div>'
beforeEach(() => {
  vi.stubGlobal('location', new URL('https://www.xiaohongshu.com/explore/one'))
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(100)
  document.body.innerHTML = `<input placeholder="搜索"><div contenteditable="true">其他编辑器</div><div class="note-detail"><div id="detail-desc">正文</div><div class="interaction-container"><div class="comments-container">${comment('old')}</div></div></div>`
})
afterEach(() => { document.body.innerHTML = ''; vi.restoreAllMocks(); vi.unstubAllGlobals() })
it('waits for the scoped editor and enabled div submit, then verifies only a new own comment', () => {
  expect(xhsReady({ phase: 'interaction', payload }).ready).toBe(false)
  document.querySelector('.interaction-container')!.insertAdjacentHTML('beforeend', composer)
  expect(xhsReady({ phase: 'interaction', payload }).ready).toBe(true)
  const prepared = xhsPage({ operation: 'prepare-interaction', payload }) as Record<string, unknown>
  const request = { ...payload, ...prepared }
  expect(document.querySelector('textarea')!.value).toBe(payload.text)
  expect(xhsReady({ phase: 'comment-submit', payload: request }).ready).toBe(false)
  const submit = document.querySelector('.submit')!
  const clicked = vi.fn()
  submit.addEventListener('click', clicked)
  expect(() => xhsPage({ operation: 'commit-interaction', payload: request })).toThrow('不可用')
  submit.removeAttribute('aria-disabled')
  expect(xhsReady({ phase: 'comment-submit', payload: request }).ready).toBe(true)
  xhsPage({ operation: 'commit-interaction', payload: request })
  expect(clicked).toHaveBeenCalledOnce()
  document.body.insertAdjacentHTML('beforeend', comment('outside'))
  document.querySelector('.comments-container')!.insertAdjacentHTML('beforeend', comment('other', 'someone'))
  expect(xhsPage({ operation: 'interaction-result', payload: request })).toMatchObject({ state: 'unknown' })
  document.querySelector('.comments-container')!.insertAdjacentHTML('beforeend', comment('new'))
  expect(xhsPage({ operation: 'interaction-result', payload: request })).toMatchObject({ state: 'confirmed' })
})
it('rejects duplicate editors, changed text and a changed note without clicking', () => {
  document.querySelector('.interaction-container')!.insertAdjacentHTML('beforeend', composer + composer)
  expect(xhsReady({ phase: 'interaction', payload }).ready).toBe(false)
  expect(() => xhsPage({ operation: 'prepare-interaction', payload })).toThrow('多个')
  document.querySelector('.undertake-comment')!.remove()
  const request = { ...payload, ...(xhsPage({ operation: 'prepare-interaction', payload }) as Record<string, unknown>) }
  const submit = document.querySelector('.submit')!
  submit.removeAttribute('aria-disabled')
  const clicked = vi.fn()
  submit.addEventListener('click', clicked)
  document.querySelector('textarea')!.value = '被改动'
  expect(() => xhsPage({ operation: 'commit-interaction', payload: request })).toThrow('文本核对不一致')
  vi.stubGlobal('location', new URL('https://www.xiaohongshu.com/explore/other'))
  expect(() => xhsPage({ operation: 'commit-interaction', payload: request })).toThrow('目标不一致')
  expect(xhsPage({ operation: 'interaction-result', payload: request })).toMatchObject({ state: 'unknown' })
  expect(clicked).not.toHaveBeenCalled()
})

it('returns one stable comment reference and removes navigation credentials from the proof', () => {
  vi.stubGlobal('location', new URL('https://www.xiaohongshu.com/search_result/one?xsec_token=private'))
  const request = { ...payload, comment_baseline: { target: payload.target, ids: ['old'] } }
  const rows = document.querySelector('.comments-container')!
  rows.insertAdjacentHTML('beforeend', comment('new'))
  const result = xhsPage({ operation: 'interaction-result', payload: request })
  expect(result).toMatchObject({ state: 'confirmed', comment_id: 'new', note_id: 'one', account_id: 'me',
    url: 'https://www.xiaohongshu.com/explore/one' })
  expect(JSON.stringify(result)).not.toContain('private')
  rows.insertAdjacentHTML('beforeend', comment('another'))
  expect(xhsPage({ operation: 'interaction-result', payload: request })).toMatchObject({state:'unknown'})
})

it('does not infer authorship from a second profile link or an unrelated page', () => {
  const request = { ...payload, comment_baseline: { target: payload.target, ids: ['old'] } }
  const rows = document.querySelector('.comments-container')!
  rows.insertAdjacentHTML('beforeend', comment('new', 'someone'))
  rows.lastElementChild!.insertAdjacentHTML('beforeend', '<a href="/user/profile/me">提及我</a>')
  expect(xhsPage({ operation: 'interaction-result', payload: request })).toMatchObject({state:'unknown'})
  rows.lastElementChild!.remove()
  rows.insertAdjacentHTML('beforeend', comment('new'))
  vi.stubGlobal('location', new URL('https://other.example/explore/one'))
  expect(xhsPage({ operation: 'interaction-result', payload: request })).toMatchObject({state:'unknown'})
})

it('never clicks after the set of comments changes while awaiting the permit', () => {
  document.querySelector('.interaction-container')!.insertAdjacentHTML('beforeend', composer)
  const request = { ...payload, ...(xhsPage({ operation: 'prepare-interaction', payload }) as Record<string, unknown>) }
  const submit = document.querySelector('.submit')!
  submit.removeAttribute('aria-disabled')
  const clicked = vi.fn()
  submit.addEventListener('click', clicked)
  document.querySelector('.comments-container')!.insertAdjacentHTML('beforeend', comment('concurrent'))
  expect(() => xhsPage({ operation: 'commit-interaction', payload: request })).toThrow('评论列表已变化')
  expect(clicked).not.toHaveBeenCalled()
})

it('ignores reply and hidden editors, refuses ambiguous send controls and unavailable pages', () => {
  document.querySelector('.interaction-container')!.insertAdjacentHTML('beforeend', composer + '<div hidden>' + composer + '</div><div class="comment-item"><textarea placeholder="评论"></textarea></div>')
  expect(xhsReady({ phase: 'interaction', payload }).ready).toBe(true)
  document.querySelector('textarea')!.readOnly = true
  expect(xhsReady({ phase: 'interaction', payload }).ready).toBe(false)
  document.querySelector('textarea')!.readOnly = false
  const request = { ...payload, ...(xhsPage({ operation: 'prepare-interaction', payload }) as Record<string, unknown>) }
  const area = document.querySelector('.undertake-comment')!
  area.querySelector('.submit')!.removeAttribute('aria-disabled')
  area.insertAdjacentHTML('beforeend', '<div class="submit">发送</div>')
  expect(() => xhsPage({ operation: 'commit-interaction', payload: request })).toThrow('多个')
  document.body.insertAdjacentHTML('beforeend', '<p>笔记不存在</p>')
  expect(xhsReady({ phase: 'interaction', payload })).toMatchObject({ ready: false, unavailable: true })
})

it.each([
  '<button aria-label="删除">发送</button>',
  '<button aria-label="发送">私信</button>',
  '<div style="opacity:0"><button>发送</button></div>',
  '<button style="visibility:hidden">发送</button>',
  '<a href="/messages">发送</a>',
  '<span>发送</span>',
  '<button><span>发送</span>并关注</button>',
  '<button>发送</button><a href="/share">发送</a>',
  '<div class="submit"><button>发送</button></div>',
  '<button formaction="/other">发布评论</button>'
])('rejects unexpected or conflicting send controls before asking for permission %s', html => {
  document.querySelector('.interaction-container')!.insertAdjacentHTML('beforeend', composer)
  document.querySelector('.submit')!.outerHTML = html
  const request = { ...payload, ...xhsPage({ operation: 'prepare-interaction', payload }) as object }
  expect(xhsReady({ phase: 'comment-submit', payload: request })).toMatchObject({ ready: false, comment_drift: true })
  expect(() => xhsPage({ operation: 'commit-interaction', payload: request })).toThrow()
})

it('does not bypass a disabled button via its surrounding label and requires stable receipt identity', () => {
  document.querySelector('.interaction-container')!.insertAdjacentHTML('beforeend', '<div class="undertake-comment"><textarea class="comment-input"></textarea><span><button disabled>发送</button></span></div>')
  const request = { ...payload, ...(xhsPage({ operation: 'prepare-interaction', payload }) as Record<string, unknown>) }
  expect(xhsReady({ phase: 'comment-submit', payload: request }).ready).toBe(false)
  const rows = document.querySelector('.comments-container')!
  rows.insertAdjacentHTML('beforeend', '<div class="comment-item"><a href="/user/profile/me">我</a><div class="content">批准的评论</div></div>')
  expect(xhsPage({ operation: 'interaction-result', payload: request })).toMatchObject({ state: 'unknown' })
})
