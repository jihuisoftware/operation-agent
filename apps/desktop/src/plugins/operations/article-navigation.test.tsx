import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { choicesFromSearch, openArticleResult } from './article-navigation'
import type { ArticleResponse } from './article-reader'
import { ArticleResults } from './article-results'
import { type LinkSnapshot, replaySearch } from './search-lesson-reader'
import type { Guest } from './types'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  globalThis.document.body.replaceChildren()
})

const origin = 'https://library.example'
const path = '/post/coffee/'
const link = '<a href="/post/coffee/">网页上的文字</a>'
const rule = { path: '/search', parameter: 'q', layout: 'list' as const }

const current: ArticleResponse = {
  session: 'fixed', revision: 8,
  article: { protocol: 1, version: 3, rule: { route: 'post', layout: 'main' }, supports_open: true, passes: 2 },
  article_choices: [{ index: 0, shares: 2, saved: false, added: true }]
}

async function fixture(html = link) {
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{ width: 20, height: 20 }] as unknown as DOMRectList)
  const visit = (url: string) => vi.stubGlobal('location', new URL(url))
  visit(origin + '/search?q=茶')
  globalThis.document.body.innerHTML = '<main><ol><li>' + html + '</li></ol></main>'

  const executeJavaScript = vi.fn(async (script: string) => (0, eval)(script))
  const loadURL = vi.fn(async (url: string) => { visit(url) })
  const guest = Object.assign(new EventTarget(), { executeJavaScript, getURL: () => globalThis.location.href, loadURL }) as unknown as Guest
  const page = { guest, origin, site: 'book', assertCurrent: vi.fn(), authorize: vi.fn(async () => Date.now() + 5000) }
  let snapshot: LinkSnapshot | undefined
  const { ids } = await replaySearch(page, rule, '茶', value => { snapshot = value })
  const recent = { ids, search: 'search', options: choicesFromSearch(current, ids, snapshot) }
  loadURL.mockClear()

  const api = vi.fn(async (action: string, _fields: Record<string, unknown>): Promise<ArticleResponse> => ({
    ...current, attempt: 'link-' + 'a'.repeat(32), expires: Date.now() / 1000 + 5,
    opening: action === 'article_open' ? 'check_link' : action === 'article_go' ? 'open_link' : 'landed'
  }))

  return { page, recent, api, loadURL, executeJavaScript, visit }
}

it('presents the exact link and independently confirms one navigation without reading or saving the article', async () => {
  const { page, recent, api, loadURL } = await fixture()
  const update = vi.fn()

  render(<ArticleResults api={api} busy={false} current={current} guest={page.guest} recent={recent}
    task={action => action(page)} update={update} />)
  expect(screen.getByText(/手机分享 2 次/)).toBeTruthy()
  expect(screen.getByText('本组新增')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '打开结果 1' }))
  expect(screen.getByRole('dialog').textContent).toContain(origin + path)
  fireEvent.click(screen.getByRole('button', { name: '取消' }))
  expect(api).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '打开结果 1' }))
  fireEvent.click(screen.getByRole('button', { name: '仅打开这一篇' }))
  await waitFor(() => expect(update).toHaveBeenCalledTimes(1))
  expect(api.mock.calls.map(([action]) => action)).toEqual(['article_open', 'article_go', 'article_landed'])
  expect(loadURL).toHaveBeenCalledExactlyOnceWith(origin + path)
  expect(JSON.stringify(api.mock.calls)).not.toMatch(/网页上的文字|茶|https:/)
})

it.each(['<a onclick="unused()" href="/post/coffee/">按钮</a>', '<a download href="/post/coffee/">下载</a>',
  link + '<a href="/post/coffee">另一条</a>', '<a href="/redirect/../post/coffee/">改写</a>'])(
  'does not offer a control or ambiguous link %s', async html => {
    const { recent } = await fixture(html)

    expect(recent.options).toBeUndefined()
  })

it.each(['replace', 'navigate', 'permission', 'redirect'])('fails closed on %s without retry', async scenario => {
  const { recent, page, api, loadURL, visit } = await fixture()
  const selected = recent.options!.items[0]

  if (scenario === 'replace') { globalThis.document.querySelector('a')!.href = '/post/coffee' }

  if (scenario === 'navigate') { visit(origin + '/search?q=水') }

  if (scenario === 'permission') {
    api.mockImplementationOnce(async () => ({ ...current, attempt: 'link-' + 'b'.repeat(32),
      opening: 'check_link', expires: Date.now() / 1000 + 5 }))
  }

  if (scenario === 'redirect') { loadURL.mockImplementationOnce(async () => { visit(origin + '/post/other') }) }

  await expect(openArticleResult(page, recent, current, selected, api)).rejects.toThrow()
  expect(loadURL).toHaveBeenCalledTimes(scenario === 'redirect' ? 1 : 0)
  expect(api.mock.calls.map(([action]) => action)).not.toContain('article_landed')
})

it.each(['pause', 'replaced', 'expired'])('checks again when dispatch returns after %s', async reason => {
  const { page, recent, api, loadURL } = await fixture()
  const controller = new AbortController()
  const choice = recent.options!.items[0]

  await expect(openArticleResult({ ...page, signal: controller.signal }, recent, current, choice, async (action, fields) => {
    const response = await api(action, fields)

    if (action === 'article_go') {
      if (reason === 'pause') { controller.abort() }

      if (reason === 'replaced') { globalThis.document.querySelector('a')!.setAttribute('role', 'button') }

      if (reason === 'expired') { response.expires = Date.now() / 1000 - 1 }
    }

    return response
  })).rejects.toThrow()
  expect(loadURL).not.toHaveBeenCalled()
  expect(api.mock.calls.map(([action]) => action)).toEqual(['article_open', 'article_go', 'cancel'])
})
