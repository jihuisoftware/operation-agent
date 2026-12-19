import { afterEach, expect, it, vi } from 'vitest'

import { demonstrateSearch, replaySearch } from './search-lesson-reader'
import type { Guest } from './types'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.replaceChildren()
})

const sites = [
  { site: 'manual-library', origin: 'https://library.example', path: '/search', parameter: 'q', layout: 'article' as const },
  { site: 'manual-forum', origin: 'https://forum.example', path: '/find', parameter: 'keyword', layout: 'list' as const }
]

function fixture(site = sites[0]) {
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{ width: 30 }] as unknown as DOMRectList)

  const open = (url: string) => {
    vi.stubGlobal('location', new URL(url))
    const word = new URL(url).searchParams.get(site.parameter)
    const key = word === '咖啡' ? 'coffee' : 'tea'
    const link = `<a href="/post/${key}">无须回传的网页内容</a>`

    document.body.innerHTML = word === '没有'
      ? '<main><p role="status" data-search-empty>没有搜索结果</p></main>'
      : site.layout === 'article' ? `<main><article>${link}</article></main>` : `<main><ol><li>${link}</li></ol></main>`
  }

  open(site.origin + site.path + '?' + site.parameter + '=示范')
  const executeJavaScript = vi.fn(async (script: string) => (0, eval)(script))
  const loadURL = vi.fn(async (url: string) => { open(url) })
  const guest = { executeJavaScript, getURL: () => location.href, loadURL } as unknown as Guest

  return { guest, site: site.site, origin: site.origin, assertCurrent: vi.fn(), loadURL, executeJavaScript, open }
}

it.each(sites)('learns $origin from a manual result page and replays two terms and an explicit empty result', async site => {
  const page = fixture(site)
  const sample = await demonstrateSearch(page)
  expect(sample).toEqual({ rule: { path: site.path, parameter: site.parameter, layout: site.layout }, count: 1 })
  expect(page.loadURL).not.toHaveBeenCalled()

  for (const [term, ids] of [['咖啡', ['post_coffee']], ['茶', ['post_tea']], ['没有', []]] as const) {
    expect(await replaySearch(page, sample.rule, term)).toEqual({ platform: site.site, intent: 'content.search', ids })
  }

  expect(page.loadURL).toHaveBeenCalledTimes(3)
})

it.each(['https://outside.example/search?q=abc', 'https://library.example/messages?q=abc',
  'https://library.example/search?q=x&token=private', 'https://library.example/search?q=x&q=y',
  'https://user@library.example/search?q=x', 'https://library.example/search?q=x#pay'])('does not inspect %s', async url => {
  const page = fixture()
  page.open(url)
  await expect(demonstrateSearch(page)).rejects.toThrow()
  expect(page.executeJavaScript).not.toHaveBeenCalled()
})

it.each(['<input type="password">', '<input autocomplete="one-time-code">', '<input autocomplete="cc-number">',
  '<iframe></iframe>', '<main></main>', '<dialog open></dialog>'])('stops before navigating a sensitive or ambiguous page %s', async html => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  document.body.insertAdjacentHTML('beforeend', html)
  await expect(demonstrateSearch(page)).rejects.toThrow()

  if (html !== '<main></main>') {
    await expect(replaySearch(page, rule, '茶')).rejects.toThrow()
    expect(page.loadURL).not.toHaveBeenCalled()
  }
})

it('stops on a redirect, changed query, drifted layout or revoked window', async () => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  page.loadURL.mockImplementationOnce(async () => page.open('https://outside.example/search?q=abc'))
  await expect(replaySearch(page, rule, '茶')).rejects.toThrow()
  page.open(page.origin + '/search?q=abc')
  page.loadURL.mockImplementationOnce(async () => page.open(page.origin + '/search?q=other'))
  await expect(replaySearch(page, rule, '茶')).rejects.toThrow()
  await expect(replaySearch(page, { ...rule, layout: 'list' }, '茶')).rejects.toThrow()
  page.assertCurrent.mockImplementation(() => { throw new Error('已撤销') })
  await expect(replaySearch(page, rule, '茶')).rejects.toThrow('已撤销')
  expect(page.loadURL).toHaveBeenCalledTimes(3)
})

it('cancels a pending load and never samples a late result after pause', async () => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  const controller = new AbortController()
  let finish!: () => void
  page.guest.stop = vi.fn()
  page.loadURL.mockImplementationOnce(() => new Promise<void>(resolve => { finish = resolve }))
  page.assertCurrent.mockImplementation(() => controller.signal.throwIfAborted())
  const pending = replaySearch({ ...page, signal: controller.signal }, rule, '茶')
  await vi.waitFor(() => expect(page.loadURL).toHaveBeenCalledOnce())
  controller.abort()
  finish()
  await expect(pending).rejects.toThrow()
  expect(page.guest.stop).toHaveBeenCalledOnce()
  expect(page.executeJavaScript).toHaveBeenCalledTimes(2)
})

it.each(['target', 'layout', 'ambiguous'])('classifies %s drift after loading without returning page details', async reason => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  page.loadURL.mockImplementationOnce(async url => {
    page.open(reason === 'target' ? 'https://elsewhere.example/search?q=private' : url)

    if (reason === 'layout') { document.body.innerHTML = '<main><li><a href="/post/secret">私有</a></li></main>' }

    if (reason === 'ambiguous') { document.body.insertAdjacentHTML('beforeend', '<main></main>') }
  })
  await expect(replaySearch(page, rule, '搜索')).rejects.toMatchObject({ reason })
})

it('does not flag a transport failure as a new site layout', async () => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  page.loadURL.mockRejectedValueOnce(new Error('offline'))
  await expect(replaySearch(page, rule, '搜索')).rejects.toThrow('未能打开')
})
