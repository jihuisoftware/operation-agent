import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { xhsPage } from './page'
import { xhsReady } from './page-ready'

const payload = { kind: 'comment', target: 'note:one', text: '批准的评论', account_id: 'me' }
const comment = (id: string, author = 'me') => `<div class="comment-item" data-comment-id="${id}"><a href="/user/profile/${author}">作者</a><div class="content">${payload.text}</div></div>`
const composer = '<div class="undertake-comment"><textarea class="comment-input"></textarea><div class="submit" aria-disabled="true">发送</div><button>取消</button></div>'
beforeEach(() => {
  vi.stubGlobal('location', new URL('https://www.xiaohongshu.com/explore/one'))
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(100)
  document.body.innerHTML = `<input placeholder="搜索"><div contenteditable="true">其他编辑器</div><div class="note-detail"><div id="detail-desc">正文</div><div class="interaction-container"><div class="comments-container">${comment('old', 'other')}</div></div></div>`
})
afterEach(() => { document.body.innerHTML = ''; vi.restoreAllMocks(); vi.unstubAllGlobals() })
it('requires both controls in the same composer and keeps drafts intact after expansion', () => {
  const root = document.querySelector('.interaction-container')!
  root.insertAdjacentHTML('beforeend', composer + '<button>取消</button>')
  const editor = document.querySelector('textarea')!
  const cancel = document.querySelector<HTMLButtonElement>('.undertake-comment button')!
  cancel.hidden = true
  const input = vi.fn()
  editor.addEventListener('input', input)
  expect(xhsReady({ phase: 'comment-editor', payload }).ready).toBe(false)
  expect(() => xhsPage({ operation: 'prepare-interaction', payload })).toThrow('尚未展开')
  cancel.hidden = false
  expect(xhsReady({ phase: 'comment-editor', payload }).ready).toBe(true)
  editor.value = '我自己的草稿'
  expect(xhsReady({ phase: 'comment-editor', payload })).toMatchObject({ ready: false, comment_draft: true })
  expect(() => xhsPage({ operation: 'prepare-interaction', payload })).toThrow('已有草稿')
  expect(editor.value).toBe('我自己的草稿')
  expect(input).not.toHaveBeenCalled()
})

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

it.each([
  ['outside the ten-comment sample', 11, payload.text],
  ['past the model excerpt', 1, '长'.repeat(310)]
] as const)('blocks a visible duplicate %s without expanding the model input', (_, count, proposal) => {
  const rows = document.querySelector('.comments-container')!
  rows.innerHTML = Array.from({ length: count }, (_, index) =>
    comment(String(index), 'other').replace(payload.text, index === count - 1 ? proposal : '另一条评论')
  ).join('')
  document.querySelector('.interaction-container')!.insertAdjacentHTML('beforeend', composer)
  const request = { ...payload, text: proposal, comment_context: { title: '', body: '正文', images: [] } }
  const detail = xhsPage({ operation: 'comment-detail', payload: request }) as { comments: string[] }
  expect(detail.comments.length).toBeLessThanOrEqual(10)
  expect(detail.comments.every(text => text.length <= 300)).toBe(true)
  expect(detail.comments).not.toContain(proposal)
  expect(xhsReady({ phase: 'comment-editor', payload: request })).toMatchObject({ ready: false, comment_changed: true })
  expect(() => xhsPage({ operation: 'prepare-interaction', payload: request })).toThrow(/已变化/)
  expect(document.querySelector('textarea')!.value).toBe('')
})

it('does not turn a known old comment number into a successful text-only receipt', () => {
  const request = { ...payload, comment_baseline: { target: payload.target, ids: ['old'], after_submit: true } }
  const rows = document.querySelector('.comments-container')!
  rows.innerHTML = comment('old')
  const check = () => xhsPage({ operation: 'interaction-result', payload: request })
  expect(check()).toMatchObject({
    state: 'unknown',
    preexisting_comment: { note_id: 'one', comment_id: 'old', account_id: 'me' }
  })
  expect(check()).not.toHaveProperty('matched_text')
  rows.innerHTML = comment('')
  const again = { ...request, comment_baseline: { ...request.comment_baseline, preexisting_id: 'old' } }
  expect(xhsPage({ operation: 'interaction-result', payload: again })).toMatchObject({ state: 'unknown' })
  rows.innerHTML = comment('old')
  rows.insertAdjacentHTML('beforeend', comment('new'))
  expect(xhsPage({ operation: 'interaction-result', payload: again })).toMatchObject({
    state: 'confirmed',
    comment_id: 'new',
    matched_text: payload.text
  })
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
  expect(xhsPage({ operation: 'interaction-result', payload: request })).toMatchObject({ state: 'confirmed', matched_text: payload.text })
})

it('matches avatar and nickname links to the same account after the comment list refreshes', () => {
  const request = { ...payload, comment_baseline: { target: payload.target, ids: ['old'] } }
  const rows = document.querySelector('.comments-container')!
  const result = () => xhsPage({ operation: 'interaction-result', payload: request })
  rows.innerHTML = `<div class="comment-item"><a class="avatar" href="/user/profile/me"><img src="/me"></a>
    <a class="name" href="/user/profile/me?source=note">我的昵称</a><div class="content"><span class="comment-content">${payload.text}</span></div></div>`
  expect(result()).toMatchObject({ state: 'confirmed', matched_text: payload.text })
  expect(result()).not.toHaveProperty('comment_id')
  rows.querySelector('.name')!.setAttribute('href', '/user/profile/other')
  expect(result()).toMatchObject({ state: 'unknown' })
  rows.querySelector('.name')!.setAttribute('href', '/user/profile/me')
  rows.querySelector('.content')!.textContent = payload.text + '不同'
  expect(result()).toMatchObject({ state: 'unknown' })
})

it('can compare the signed-in avatar and nickname when a comment lacks profile links', () => {
  const request = { ...payload, comment_baseline: { target: payload.target, ids: ['old'] } }
  document.body.insertAdjacentHTML('beforeend', '<nav><a href="/user/profile/me"><img src="https://a.example/me"><span class="nickname">小明</span></a></nav>')
  const rows = document.querySelector('.comments-container')!
  rows.innerHTML = `<div class="comment-item"><img class="avatar" src="https://a.example/me"><span class="name">小明</span><div class="content">${payload.text}</div></div>`
  const result = () => xhsPage({ operation: 'interaction-result', payload: request })
  expect(result()).toMatchObject({ state: 'confirmed' })
  rows.querySelector('.name')!.textContent = '其他人'
  expect(result()).toMatchObject({ state: 'unknown' })
  rows.querySelector('.name')!.textContent = '小明'
  rows.querySelector('img')!.src = 'https://a.example/other'
  expect(result()).toMatchObject({ state: 'unknown' })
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
  const request = { ...payload, ...xhsPage({ operation: 'prepare-interaction', payload }) as object }
  document.querySelector('.submit')!.outerHTML = html
  expect(xhsReady({ phase: 'comment-submit', payload: request })).toMatchObject({ ready: false, comment_drift: true })
  expect(() => xhsPage({ operation: 'commit-interaction', payload: request })).toThrow()
})

it('does not bypass a disabled button via its surrounding label', () => {
  document.querySelector('.interaction-container')!.insertAdjacentHTML('beforeend', '<div class="undertake-comment"><textarea class="comment-input"></textarea><span><button disabled>发送</button></span><button>取消</button></div>')
  const request = { ...payload, ...(xhsPage({ operation: 'prepare-interaction', payload }) as Record<string, unknown>) }
  expect(xhsReady({ phase: 'comment-submit', payload: request }).ready).toBe(false)
})
