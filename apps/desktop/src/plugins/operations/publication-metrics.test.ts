import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { collectionScript } from './collection-page'
import { metricPage } from './publication-metrics'
import { currentRead } from './read-session'
import type { BrowserCommand } from './types'

const target = { note_id: 'a'.repeat(24), account_id: 'me' }
const url = 'https://www.xiaohongshu.com/explore/' + target.note_id

const markup = `<div class="note-detail"><div class="author"><a href="/user/profile/me">本人</a></div>
  <div class="like-wrapper"><span class="count">0</span></div>
  <div class="chat-wrapper"><span class="count">1,234</span></div>
  <div class="collect-wrapper"><span class="count">1.2万</span></div>
  <div class="comments-container"><div class="like-wrapper"><span class="count">9</span></div></div>
  <div hidden class="like-wrapper"><span class="count">42</span></div>
  <p>无需返回的正文</p></div>`

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(100)
  vi.stubGlobal('location', new URL(url + '?xsec_token=secret'))
  document.body.innerHTML = markup
})

afterEach(() => {
  document.body.replaceChildren()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('executes in an isolated document and returns only exact public counters for the original note', () => {
  const injected = new Function('return ' + collectionScript(target))
  expect(injected()).toEqual({ ready: true, counts: { likes: 0, comments: 1234 } })
  document.querySelector('.note-detail')!.insertAdjacentHTML('beforeend', '<div class="chat-wrapper"><span class="count">2</span></div>')
  expect(metricPage(target)).toEqual({ ready: true, counts: { likes: 0 } })
})

it.each(['https://other.example/explore/' + target.note_id, url + '/extra', url.replace('aaaa', 'bbbb')])(
  'rejects unrelated pages %s', address => {
    vi.stubGlobal('location', new URL(address))
    expect(metricPage(target)).toEqual({ ready: false })
  }
)

it('stops on account ambiguity, challenge pages and multiple posts', () => {
  expect(metricPage({ ...target, account_id: 'other' }).ready).toBe(false)
  document.body.insertAdjacentHTML('beforeend', '<div class="captcha"></div>')
  expect(metricPage(target).ready).toBe(false)
  document.body.innerHTML = markup + markup
  expect(metricPage(target).ready).toBe(false)
})

it('cannot use a legacy read handshake to acquire counters', () => {
  const command: BrowserCommand = { id: 'job', kind: 'account', expires: 0, payload: { readonly_inventory: 'xiaohongshu_metrics' } }
  expect(currentRead(command)).toBe(false)
  const attempt = { id: 'read', generation: 3, endpoint_id: 'web' }
  expect(currentRead({ ...command, read_attempt: attempt }, { id: 'web', generation: 4, ready: true })).toBe(false)
})
