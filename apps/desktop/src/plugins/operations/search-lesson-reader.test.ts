import { afterEach, expect, it, vi } from 'vitest'

import { articlePath } from './article-reader'
import { authorizedPage, demonstrateSearch, replaySearch, SearchSections } from './search-lesson-reader'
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
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{ width: 30, height: 18 }] as unknown as DOMRectList)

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
  const guest = Object.assign(new EventTarget(), { executeJavaScript, getURL: () => location.href, loadURL }) as unknown as Guest

  return { guest, site: site.site, origin: site.origin, assertCurrent: vi.fn(), authorize: vi.fn(async (_phase: 'navigate' | 'ready' | 'observe') => Date.now() + 5000),
    loadURL, executeJavaScript, open }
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

const related = '<ol><li><a href="/post/other">推荐</a></li></ol>'
const hits = '<ul><li><a href="/post/target">结果</a></li></ul>'
const region = '<section aria-label="搜索结果">' + hits + '</section>'
const headingRegion = '<section aria-labelledby="hits"><h2 id="hits">検索結果</h2>' + hits + '</section>'
const titled = '<section><h2>搜索结果（12）</h2>' + hits + '</section>'
const suggestions = '<section><h2>推荐阅读</h2>' + related + '</section>'
const posts = '<section><h3>帖子（3）</h3>' + hits + '</section>'
const articles = '<section><h3>Articles</h3><article><a href="/article/story">故事</a></article></section>'
const divided = (inside: string) => region.replace(hits, inside)

it('waits for a section choice without reading links, then follows meaning after a reorder and refuses a substitute', async () => {
  const page = fixture()
  document.querySelector('main')!.innerHTML = suggestions + divided(posts + articles)
  const reads = Array.from(document.querySelectorAll('a')).map(link => vi.spyOn(link, 'getAttribute'))
  const offer = await demonstrateSearch(page).catch(error => error)
  expect(offer).toBeInstanceOf(SearchSections)
  expect(await page.executeJavaScript.mock.results.at(-1)!.value).toEqual({ choices: ['articles-article', 'posts-list'] })

  for (const read of reads) { expect(read).not.toHaveBeenCalledWith('href') }
  const { rule } = await demonstrateSearch(page, { offer, layout: 'posts-list' })
  expect(rule).toEqual({ path: '/search', parameter: 'q', layout: 'posts-list' })
  expect(reads[0]).not.toHaveBeenCalledWith('href')
  expect(reads[2]).not.toHaveBeenCalledWith('href')
  expect(await page.executeJavaScript.mock.results.at(-1)!.value).toEqual({ layout: 'posts-list', ids: ['post_target'] })
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    document.querySelector('main')!.innerHTML = divided(articles + posts.replace('（3）', '')) + suggestions
  })
  expect((await replaySearch(page, rule, '茶')).ids).toEqual(['post_target'])
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    document.querySelector('main')!.innerHTML = divided(articles)
  })
  await expect(replaySearch(page, rule, '咖啡')).rejects.toMatchObject({ reason: 'layout' })
  expect(await page.executeJavaScript.mock.results.at(-1)!.value).toEqual({ changed: true })
})

it('rechecks all candidates before reading a section choice and binds empty evidence to the selected section', async () => {
  const page = fixture()
  const main = document.querySelector('main')!
  main.innerHTML = divided(posts + articles)
  const offer = await demonstrateSearch(page).catch(error => error)
  main.innerHTML = divided(posts + articles.replace('Articles', '笔记'))
  const read = vi.spyOn(main.querySelector('a')!, 'getAttribute')
  await expect(demonstrateSearch(page, { offer, layout: 'posts-list' })).rejects.toMatchObject({ reason: 'layout' })
  expect(read).not.toHaveBeenCalledWith('href')
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    const root = document.querySelector('main')!
    root.innerHTML = divided(articles + posts.replace(hits, root.innerHTML))
  })
  const rule = { path: '/search', parameter: 'q', layout: 'posts-list' as const }
  expect((await replaySearch(page, rule, '没有')).ids).toEqual([])
  await expect(replaySearch(page, rule, '没有')).rejects.toMatchObject({ reason: 'layout' })
})

it.each([posts + posts, posts + posts.replace(hits, ''), posts + articles.replace('Articles', 'Posts'), posts.replace('<h3', '<h3 hidden'),
  posts.replace(hits, articles), posts.replace('<section>', '<section aria-label="广告">'),
  posts + suggestions, posts + articles.replace('Articles', 'Articles for you')])(
  'does not offer a section choice for duplicate, hidden or unrecognized nested labels %#', async markup => {
    const page = fixture()
    document.querySelector('main')!.innerHTML = divided(markup)
    await expect(demonstrateSearch(page)).rejects.toMatchObject({ reason: 'ambiguous' })
  })

it('expires the section choice and rejects an invented category before re-reading the guest', async () => {
  const page = fixture()
  document.querySelector('main')!.innerHTML = divided(posts + articles)
  const offer = await demonstrateSearch(page).catch(error => error)
  await expect(demonstrateSearch(page, { offer, layout: 'notes-list' })).rejects.toThrow(/已失效/)
  vi.spyOn(performance, 'now').mockReturnValue(offer.expires)
  await expect(demonstrateSearch(page, { offer, layout: 'posts-list' })).rejects.toThrow(/已失效/)
  expect(page.executeJavaScript).toHaveBeenCalledTimes(1)
})

it.each([
  ['heading-list', hits],
  ['heading-article', '<article><a href="/post/target">结果</a></article>']
])('binds %s to a plain section title, ignoring counts and adjacent recommendations', async (layout, cards) => {
  const page = fixture()
  const main = document.querySelector('main')!
  const actual = titled.replace(hits, cards)
  main.innerHTML = suggestions + actual
  const other = vi.spyOn(main.querySelector('a')!, 'getAttribute')
  const { rule } = await demonstrateSearch(page)
  expect(rule).toEqual({ path: '/search', parameter: 'q', layout })
  expect(other).not.toHaveBeenCalledWith('href')
  expect(await page.executeJavaScript.mock.results.at(-1)!.value).toEqual({ layout, ids: ['post_target'] })
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    document.querySelector('main')!.innerHTML = actual.replace('（12）', ' (3)') + suggestions
  })
  expect((await replaySearch(page, rule, '茶')).ids).toEqual(['post_target'])
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    const root = document.querySelector('main')!
    root.innerHTML = titled.replace(hits, root.innerHTML).replace('（12）', '') + suggestions
  })
  expect((await replaySearch(page, rule, '没有')).ids).toEqual([])
})

it.each([
  suggestions, titled + titled, titled + region, titled.replace('<h2', '<h2 hidden'),
  titled.replace('（12）', '（茶）'), titled.replace('（12）', '(12）'),
  titled.replace('搜索结果（12）', '<span>搜索结果</span>'),
  titled.replace(hits, '<h3>推荐阅读</h3>' + hits), titled.replace(hits, suggestions),
  suggestions.replace(related, titled), '<aside>' + titled + '</aside>',
  titled.replace('<section>', '<section aria-label="推荐阅读">'),
  titled.replace('<section>', '<section role="navigation">'),
  '<section>' + hits + '<h2>搜索结果</h2></section>'
])('rejects an ambiguous, misleading or missing result title before inspecting links %#', async markup => {
  const page = fixture()
  document.querySelector('main')!.innerHTML = markup
  const reads = vi.spyOn(document.querySelector('a')!, 'getAttribute')
  await expect(demonstrateSearch(page)).rejects.toMatchObject({ reason: 'ambiguous' })
  expect(reads).not.toHaveBeenCalledWith('href')
})

it.each([[region, titled], [hits, titled], [titled, region], [titled, hits]])(
  'requires a fresh demonstration when switching heading, named and page-wide scopes %#', async (initial, changed) => {
    const page = fixture()
    document.querySelector('main')!.innerHTML = initial
    const { rule } = await demonstrateSearch(page)
    page.loadURL.mockImplementationOnce(async url => {
      page.open(url)
      document.querySelector('main')!.innerHTML = changed
    })
    await expect(replaySearch(page, rule, '茶')).rejects.toMatchObject({ reason: 'layout' })
    expect(await page.executeJavaScript.mock.results.at(-1)!.value).toEqual({ changed: true })
  })

it('recognizes an explicit local heading and discards its text and generated ID before leaving the guest', async () => {
  const page = fixture()
  document.querySelector('main')!.innerHTML = related + headingRegion
  const { rule } = await demonstrateSearch(page)
  expect(rule.layout).toBe('region-list')
  expect(await page.executeJavaScript.mock.results.at(-1)!.value).toEqual({ layout: 'region-list', ids: ['post_target'] })
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    document.querySelector('main')!.innerHTML = headingRegion.replaceAll('"hits"', '"hits-89"') + related
  })
  expect((await replaySearch(page, rule, '茶')).ids).toEqual(['post_target'])
})

it.each([
  headingRegion.replace('<h2', '<h2 hidden'),
  headingRegion.replace('検索結果', '<span>検索結果</span>'),
  headingRegion.replace('aria-labelledby', 'aria-label="搜索结果" aria-labelledby'),
  headingRegion.replace('labelledby="hits"', 'labelledby="hits extra"'),
  headingRegion + '<h3 id="hits">重复引用</h3>',
  headingRegion.replace('検索結果', '猜你喜欢'),
  region.replace('搜索结果', '猜你想看'),
  region.replace(hits, headingRegion.replace('検索結果', '相关推荐')),
  '<h2 id="hits">搜索结果</h2><section aria-labelledby="hits">' + hits + '</section>',
  '<section aria-labelledby="hits">' + hits + '</section>',
  '<section aria-labelledby="x,body">' + hits + '</section>'
])('never treats a broken or conflicting heading as a page-wide result list %#', async markup => {
  const page = fixture()
  document.querySelector('main')!.innerHTML = markup
  await expect(demonstrateSearch(page)).rejects.toMatchObject({ reason: 'ambiguous' })
  expect(await page.executeJavaScript.mock.results.at(-1)!.value).toEqual({ ambiguous: true })
})

it.each(sites)('filters sponsored cards before reading their addresses on $layout pages', async site => {
  const page = fixture(site)
  const tag = site.layout === 'list' ? 'li' : 'article'

  const insert = () => {
    const first = document.querySelector(tag)!
    const paid = '<a href="/post/paid">标题</a><a href="/post/paid" rel="nofollow SpOnSoReD">更多</a>'

    first.insertAdjacentHTML('beforebegin', [
      '<' + tag + '>' + paid + '</' + tag + '>',
      '<' + tag + ' data-promoted><a href="/post/ad">广告</a></' + tag + '>',
      '<' + tag + '><span aria-label="推荐阅读"></span><a href="/post/other">推荐</a></' + tag + '>'
    ].join(''))
    const link = document.querySelector('a[href="/post/paid"]')!

    return vi.spyOn(link, 'getAttribute')
  }

  const reads = insert()
  const { rule, count } = await demonstrateSearch(page)
  expect(count).toBe(1)
  expect(reads).not.toHaveBeenCalledWith('href')
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    insert()
  })
  expect((await replaySearch(page, rule, '咖啡')).ids).toEqual(['post_coffee'])
  expect(await page.executeJavaScript.mock.results.at(-1)!.value).toEqual({ layout: site.layout, ids: ['post_coffee'] })
})

it.each(['data-recommended', 'data-sponsored', 'aria-label="Sponsored"', 'aria-label="おすすめ"'])(
  'does not learn from a list containing only a marked placement %s', async attribute => {
    const page = fixture()
    document.querySelector('main')!.innerHTML = hits.replace('<li', '<li ' + attribute)
    await expect(demonstrateSearch(page)).rejects.toMatchObject({ reason: 'ambiguous' })
  })

it('binds the result region and never returns a recommendation to the renderer', async () => {
  const page = fixture()
  document.querySelector('main')!.innerHTML = related + region
  const sample = await demonstrateSearch(page)
  expect(sample).toEqual({ rule: { path: '/search', parameter: 'q', layout: 'region-list' }, count: 1 })
  page.loadURL.mockImplementation(async url => {
    page.open(url)
    document.querySelector('main')!.innerHTML = region + related
  })
  expect((await replaySearch(page, sample.rule, '咖啡')).ids).toEqual(['post_target'])
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    document.querySelector('main')!.innerHTML = related
  })
  await expect(replaySearch(page, sample.rule, '茶')).rejects.toMatchObject({ reason: 'layout' })
  expect(await page.executeJavaScript.mock.results.at(-1)!.value).toEqual({ changed: true })
})

it.each([region + region, hits + related, region.replace('<section', '<section hidden') + related,
  '<aside>' + region + '</aside>', '<nav>' + related + '</nav>', '<aside><p role="status" data-search-empty></p></aside>',
  region.replace(hits, hits + related), region.replace(hits, '') + related])(
  'refuses to merge or fall back from ambiguous search results %#', async markup => {
    const page = fixture()
    document.querySelector('main')!.innerHTML = markup
    await expect(demonstrateSearch(page)).rejects.toMatchObject({ reason: 'ambiguous' })
  })

it('requires a new demonstration if a page-wide list gains a result region', async () => {
  const page = fixture(sites[1])
  const { rule } = await demonstrateSearch(page)
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    document.querySelector('main')!.innerHTML = region
  })
  await expect(replaySearch(page, rule, '茶')).rejects.toMatchObject({ reason: 'layout' })
  expect(await page.executeJavaScript.mock.results.at(-1)!.value).toEqual({ changed: true })
})

it('keeps empty results in the approved region and freezes if only a page-wide status remains', async () => {
  const page = fixture()
  document.querySelector('main')!.innerHTML = region
  const { rule } = await demonstrateSearch(page)
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    const root = document.querySelector('main')!
    root.innerHTML = related + region.replace(hits, root.innerHTML)
  })
  expect((await replaySearch(page, rule, '没有')).ids).toEqual([])
  await expect(replaySearch(page, rule, '没有')).rejects.toMatchObject({ reason: 'layout' })
})

it('keeps collection identity through search and article selection without treating controls as articles', async () => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  const long = 'a'.repeat(80)

  const paths = ['/docs/search', '/community/posts/edit', '/library/guides/login', '/posts/publish',
    '/admin/posts/demo', '/ja/forum/posts/demo?token=secret', '/ja/forum/posts/demo',
    '/ja/community/posts/demo', '/library/guides/demo', '/articles/demo', '/zh-Hant/knowledge-base/discussions/' + long]

  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    document.querySelector('article')!.innerHTML = paths.map(path => '<a href="' + path + '">文章</a>').join('')
  })
  const { ids } = await replaySearch(page, rule, '茶')
  expect(ids).toEqual(['ja-forum-posts_demo', 'ja-community-posts_demo', 'library-guides_demo', 'articles_demo',
    'zh-Hant-knowledge-base-discussions_' + long])
  const recent = { ids, search: 'recent' }
  page.open(page.origin + '/ja/community/posts/demo')
  expect(articlePath(page, recent)).toBe('/ja/community/posts/demo')
  page.open(page.origin + '/ko/community/posts/demo')
  expect(() => articlePath(page, recent)).toThrow()
})

it('keeps the language and article type bound to each visible link even when the identifier is identical', async () => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    const paths = ['/ja/post/coffee', '/ko/post/coffee', '/dm/post/coffee', '/ja/post/coffee?secret=1', '/post/coffee']
    document.querySelector('article')!.innerHTML = paths.map(path => `<a href="${path}">内容</a>`).join('')
  })
  const { ids } = await replaySearch(page, rule, '咖啡')
  expect(ids).toEqual(['ja-post_coffee', 'ko-post_coffee', 'post_coffee'])
  const recent = { search: 'token', ids: [...ids] }
  page.open(page.origin + '/ja/post/coffee')
  expect(articlePath(page, recent)).toBe('/ja/post/coffee')
  page.open(page.origin + '/ja/note/coffee')
  expect(() => articlePath(page, recent)).toThrow()
  page.open(page.origin + '/fr/post/coffee')
  expect(() => articlePath(page, recent)).toThrow()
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

it.each(['navigate', 'observe'])('stops at the revoked %s phase without collecting a result', async denied => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  page.executeJavaScript.mockClear()
  page.authorize.mockImplementation(async phase => {
    if (phase === denied) { throw new Error('技能已停用') }

    return Date.now() + 5000
  })
  await expect(replaySearch(page, rule, '茶')).rejects.toThrow('技能已停用')
  expect(page.loadURL).toHaveBeenCalledTimes(denied === 'navigate' ? 0 : 1)
  expect(page.executeJavaScript).toHaveBeenCalledTimes(denied === 'navigate' ? 1 : 2)
})

it.each([
  { revision: 2 }, { attempt: 'other' }, { session: 'b'.repeat(64) },
  { phase: 'observe' as const }, { paused: true }, { expires: 0 }
])('rejects an expired or mismatched browser check %o without navigating', async changed => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  const permit = { attempt: 'original', revision: 1, session: 'a'.repeat(64), guard_version: 1 }
  const api = vi.fn(async () => ({ ...permit, phase: 'navigate' as const, expires: Date.now() / 1000 + 5, ...changed }))
  await expect(replaySearch(authorizedPage(page, permit, api), rule, '茶')).rejects.toThrow(/许可已失效/)
  expect(api).toHaveBeenCalledExactlyOnceWith('gate', { attempt: 'original', revision: 1, phase: 'navigate' })
  expect(page.loadURL).not.toHaveBeenCalled()
})

it.each([{ repair_version: undefined }, { version: 2 }, { blocked: undefined }, { paused: true }])(
  'requires the frozen version and an explicit repair grant throughout discovery %o', async changed => {
    const page = fixture()

    const permit = { attempt: 'repair', revision: 4, session: 'a'.repeat(64), guard_version: 1,
      blocked: 'layout' as const, repair_version: 1, version: 1 }

    const api = vi.fn(async () => ({ ...permit, phase: 'navigate' as const, expires: Date.now() / 1000 + 5, ...changed }))
    expect(() => authorizedPage(page, permit, api)).toThrow(/许可已失效/)
    await expect(authorizedPage(page, permit, api, 1).authorize('navigate')).rejects.toThrow(/许可已失效/)
    expect(page.loadURL).not.toHaveBeenCalled()
    expect(page.executeJavaScript).not.toHaveBeenCalled()
  }
)

it('does not execute an older one-shot permission without phase checks', () => {
  const page = fixture()
  expect(() => authorizedPage(page, { attempt: 'legacy', revision: 1 }, vi.fn())).toThrow(/更新/)
  expect(page.executeJavaScript).not.toHaveBeenCalled()
  expect(page.loadURL).not.toHaveBeenCalled()
})

it.each(['navigate', 'observe'])('rejects a same-address reload during the %s check', async stale => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  page.executeJavaScript.mockClear()
  page.authorize.mockImplementation(async phase => {
    if (phase === stale) { page.guest.dispatchEvent(new Event('did-start-navigation')) }

    return Date.now() + 5000
  })
  await expect(replaySearch(page, rule, '茶')).rejects.toThrow(/网页已变化/)
  expect(page.loadURL).toHaveBeenCalledTimes(stale === 'navigate' ? 0 : 1)
  expect(page.executeJavaScript).toHaveBeenCalledTimes(stale === 'navigate' ? 1 : 2)
})

it.each([
  '<form action="/search" method="POST"><input name="q"></form>',
  '<form action="/search"><button formmethod="post">搜索</button></form>',
  '<form action="/home"><button formaction="/search" formmethod="POST">搜索</button></form>'
])('freezes an entry that now submits instead of searching: %s', async markup => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  document.body.insertAdjacentHTML('beforeend', markup)
  const submit = vi.fn()
  document.querySelector('form')!.addEventListener('submit', submit)
  await expect(replaySearch(page, rule, '茶')).rejects.toMatchObject({ reason: 'method' })
  expect(page.loadURL).not.toHaveBeenCalled()
  expect(submit).not.toHaveBeenCalled()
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
  expect(page.executeJavaScript).toHaveBeenCalledTimes(3)
})

it('stops on a login challenge without inspecting the form or classifying it as permanent drift', async () => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  document.body.insertAdjacentHTML('beforeend', '<form action="/search" method="post"><input type="password"></form>')
  const read = vi.spyOn(document.querySelector('form')!, 'getAttribute')
  await expect(replaySearch(page, rule, '茶')).rejects.toMatchObject({ reason: 'blocked' })
  expect(read).not.toHaveBeenCalled()
  expect(page.loadURL).not.toHaveBeenCalled()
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

it('rejects busy manual demonstrations and old-backend observations without exporting stale links', async () => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  document.querySelector('main')!.setAttribute('aria-busy', 'true')
  await expect(demonstrateSearch(page)).rejects.toMatchObject({ reason: 'failed' })
  expect(await page.executeJavaScript.mock.results.at(-1)!.value).toEqual({ loading: true })
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    document.querySelector('main')!.innerHTML = '<section aria-busy="true"><p role="status" data-search-empty></p></section>'
  })
  await expect(replaySearch(page, rule, '搜索')).rejects.toMatchObject({ reason: 'failed' })
  expect(page.authorize.mock.calls.map(([phase]) => phase)).toEqual(['navigate', 'observe'])
})

it('waits for the final list and obtains fresh observation permission before reading IDs', async () => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  const seen: unknown[] = []
  let pending = false
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    pending = true
    document.querySelector('main')!.setAttribute('aria-busy', 'true')
  })
  page.executeJavaScript.mockImplementation(async (code: string) => {
    const result = await (0, eval)(code)

    if (pending) {
      seen.push(result)

      if (seen.length === 1) {
        document.querySelector('a')!.setAttribute('href', '/post/latest')
        document.querySelector('main')!.removeAttribute('aria-busy')
      }
    }

    return result
  })
  const reader = { ...page, waitForResults: true }
  expect((await replaySearch(reader, rule, '搜索')).ids).toEqual(['post_latest'])
  expect(page.authorize.mock.calls.map(([phase]) => phase)).toEqual(['navigate', 'ready', 'observe'])
  expect(seen.slice(0, -1)).toEqual([true, false])
  expect(page.loadURL).toHaveBeenCalledTimes(1)
})

it.each(['links', 'main', 'churn', 'abort'])('waits for unmarked result updates before requesting IDs on %s', async kind => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  const controller = new AbortController()
  const read = vi.fn()
  vi.useFakeTimers()

  try {
    page.loadURL.mockImplementationOnce(async url => {
      page.open(url)
      const link = document.querySelector('a')!
      const get = link.getAttribute.bind(link)
      vi.spyOn(link, 'getAttribute').mockImplementation(name => {
        if (name === 'href') { read(get(name)) }

        return get(name)
      })

      if (kind === 'abort') { setTimeout(() => controller.abort(), 90) }
      else if (kind === 'churn') {
        let change = 0
        setInterval(() => link.setAttribute('href', '/post/item' + ++change), 90)
      } else {
        setTimeout(() => link.setAttribute('href', '/post/intermediate'), 160)
        setTimeout(() => {
          if (kind === 'links') { link.setAttribute('href', '/post/final') }
          else { document.body.innerHTML = '<main><article><a href="/post/final">新结果</a></article></main>' }
        }, 430)
      }
    })
    const task = replaySearch({ ...page, waitForResults: true, signal: controller.signal }, rule, '咖啡')
    const stopped = kind === 'abort' || kind === 'churn'

    const check = stopped
      ? expect(task).rejects.toMatchObject({ reason: kind === 'abort' ? 'blocked' : 'failed' })
      : expect(task).resolves.toMatchObject({ ids: ['post_final'] })

    await vi.advanceTimersByTimeAsync(3200)
    await check
    expect(read.mock.calls.flat()).toEqual(kind === 'links' ? ['/post/final'] : [])
    expect(page.authorize.mock.calls.map(([phase]) => phase)).toEqual(stopped ? ['navigate', 'ready'] : ['navigate', 'ready', 'observe'])
    expect(page.loadURL).toHaveBeenCalledTimes(1)
  } finally {
    vi.clearAllTimers()
    vi.useRealTimers()
  }
})

it.each(['shell', 'unsupported', 'unresponsive'])('bounds readiness checks before judging an unmarked %s page', async kind => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  vi.useFakeTimers()

  try {
    page.loadURL.mockImplementationOnce(async url => {
      page.open(url)
      const root = document.querySelector('main')!
      root.innerHTML = '<div></div>'

      if (kind === 'shell') {
        setTimeout(() => { root.innerHTML = '<article><a href="/post/mounted">结果</a></article>' }, 720)
      }

      if (kind === 'unresponsive') {
        page.executeJavaScript.mockImplementationOnce(() => new Promise(() => {}))
      }
    })
    const task = replaySearch({ ...page, waitForResults: true }, rule, '咖啡')

    const check = kind === 'shell'
      ? expect(task).resolves.toMatchObject({ ids: ['post_mounted'] })
      : expect(task).rejects.toMatchObject({ reason: kind === 'unsupported' ? 'ambiguous' : 'failed' })

    await vi.advanceTimersByTimeAsync(3200)
    expect(page.authorize.mock.calls.map(([phase]) => phase)).toEqual(kind === 'unresponsive'
      ? ['navigate', 'ready'] : ['navigate', 'ready', 'observe'])
    await check
    expect(page.loadURL).toHaveBeenCalledTimes(1)
  } finally {
    vi.useRealTimers()
  }
})

it.each(['reload', 'private', 'abort', 'method', 'timeout'])('stops before accessing links on %s while loading', async kind => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  const controller = new AbortController()
  let loaded = false
  const seen: unknown[] = []

  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    document.body.setAttribute('aria-busy', 'true')
    loaded = true
  })
  page.executeJavaScript.mockImplementation(async code => {
    const value = (0, eval)(code)

    if (!loaded) { return value }
    seen.push(value)

    if (kind === 'reload') { page.guest.dispatchEvent(new Event('did-start-navigation')) }

    if (kind === 'abort') { controller.abort() }

    if (kind === 'private') { document.body.insertAdjacentHTML('beforeend', '<div role="log"></div>') }

    if (kind === 'method') { document.body.insertAdjacentHTML('beforeend', '<form method="post"></form>') }

    return value
  })
  const reader = { ...page, waitForResults: true, signal: controller.signal }
  const reason = kind === 'timeout' ? 'failed' : kind === 'method' ? 'method' : 'blocked'
  vi.useFakeTimers()

  try {
    const stopped = expect(replaySearch(reader, rule, '茶')).rejects.toMatchObject({ reason })
    await vi.advanceTimersByTimeAsync(3000)
    await stopped
    expect(page.loadURL).toHaveBeenCalledTimes(1)
    expect(page.authorize.mock.calls.map(([phase]) => phase)).toEqual(['navigate', 'ready'])
    expect(seen[0]).toBe(true)
    expect(seen.every(value => value === true || value === null || value === 'method')).toBe(true)
  } finally {
    document.body.removeAttribute('aria-busy')
    vi.useRealTimers()
  }
})

it.each(['reload', 'expired'])('discards the final result on %s while the guest is returning IDs', async kind => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  const now = Date.now()
  vi.spyOn(Date, 'now').mockReturnValue(now)
  page.executeJavaScript.mockImplementation(async code => {
    const result = (0, eval)(code)

    if (result?.ids) {
      if (kind === 'reload') { page.guest.dispatchEvent(new Event('did-start-navigation')) }

      if (kind === 'expired') { vi.mocked(Date.now).mockReturnValue(now + 6000) }
    }

    return result
  })
  await expect(replaySearch({ ...page, waitForResults: true }, rule, '搜索')).rejects.toMatchObject({ reason: 'blocked' })
})

it('does not flag a transport failure as a new site layout', async () => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  page.loadURL.mockRejectedValueOnce(new Error('offline'))
  await expect(replaySearch(page, rule, '搜索')).rejects.toThrow('未能打开')
})

it('requires a new demonstration after a same-site language redirect', async () => {
  const page = fixture({ ...sites[0], path: '/ja/search' })
  const { rule } = await demonstrateSearch(page)
  page.loadURL.mockImplementationOnce(async url => page.open(url.replace('/ja/', '/ko/')))
  await expect(replaySearch(page, rule, '紅茶')).rejects.toMatchObject({ reason: 'target' })
})

it.each(['427851', '42 78 51', '验证码 5120', '認証コード 5109', '비밀번호 Test', 'PIN 9071',
  '4111 1111 1111 1111', 'Private message sample'])('does not authorize private search input %#', async value => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  await expect(replaySearch(page, rule, value)).rejects.toThrow(/敏感|公开关键词/)
  expect(page.authorize).not.toHaveBeenCalled()
  expect(page.loadURL).not.toHaveBeenCalled()
})

it.each(['café&send', '珈琲\u200b', 'a\u202eb', 'a\n私信', '咖啡÷测试'])(
  'does not send an invalid localized term %# for navigation', async term => {
    const page = fixture()
    const { rule } = await demonstrateSearch(page)
    await expect(replaySearch(page, rule, term)).rejects.toThrow(/公开关键词/)
    expect(page.authorize).not.toHaveBeenCalled()
    expect(page.loadURL).not.toHaveBeenCalled()
  }
)

it.each([
  ['<input autocomplete="current-password">', 'blocked'],
  ['<div role="log"></div>', 'blocked'],
  ['<form method="post" action="/search"></form>', 'method'],
  ['<div data-private></div>', 'blocked'],
  ['<base href="https://outside.example/">', 'blocked']
])('checks a same-document change during authorization before sending a keyword %s', async (marker, reason) => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  page.authorize.mockImplementation(async phase => {
    if (phase === 'navigate') { document.body.insertAdjacentHTML('beforeend', marker) }

    return Date.now() + 5000
  })
  await expect(replaySearch(page, rule, '示范')).rejects.toMatchObject({ reason })
  expect(page.loadURL).not.toHaveBeenCalled()
})

it('does not learn a result hidden by its parent or treat a hidden status as an empty result', async () => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    document.querySelector('main')!.insertAdjacentHTML('afterbegin',
      '<article style="opacity:0"><a href="/post/private">隐藏链接</a></article>')
  })
  expect((await replaySearch(page, rule, '咖啡')).ids).toEqual(['post_coffee'])
  page.loadURL.mockImplementationOnce(async url => {
    page.open(url)
    document.querySelector('[role=status]')!.setAttribute('hidden', '')
  })
  await expect(replaySearch(page, rule, '没有')).rejects.toMatchObject({ reason: 'ambiguous' })
})

it('does not spend a permission that expires during the final document check', async () => {
  const page = fixture()
  const { rule } = await demonstrateSearch(page)
  const start = Date.now()
  const now = vi.spyOn(Date, 'now').mockReturnValue(start)
  page.authorize.mockImplementationOnce(async () => {
    page.executeJavaScript.mockImplementationOnce(async () => {
      now.mockReturnValue(start + 2000)

      return { safe: true }
    })

    return start + 1000
  })
  await expect(replaySearch(page, rule, '咖啡')).rejects.toThrow(/许可已失效/)
  expect(page.loadURL).not.toHaveBeenCalled()
})
