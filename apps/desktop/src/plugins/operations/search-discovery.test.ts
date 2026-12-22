import { afterEach, expect, it, vi } from 'vitest'

import { discoverEntries, probeEntry } from './search-discovery'
import { demonstrateSearch, replaySearch } from './search-lesson-reader'
import type { Guest } from './types'

const origin = 'https://books.example'
const search = '<form action="/search"><input type="search" name="q" value="private"><button>搜索</button></form>'
const find = '<form role="search" method="GET" action="/find"><input name="kw"></form>'
const route = { path: '/search', parameter: 'q' }

function fixture(markup: string) {
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{ width: 120, height: 32, left: 10, top: 10 }] as unknown as DOMRectList)
  vi.stubGlobal('location', new URL(origin))
  document.body.innerHTML = markup
  const executeJavaScript = vi.fn(async (script: string) => (0, eval)(script))

  const loadURL = vi.fn(async (url: string) => {
    vi.stubGlobal('location', new URL(url))
    document.body.innerHTML = '<main><article><a href="/post/a">private</a></article></main>'
  })

  const guest = Object.assign(new EventTarget(), { executeJavaScript, getURL: () => location.href, loadURL }) as unknown as Guest

  return { guest, origin, site: 'manual-book', assertCurrent: vi.fn(), authorize: vi.fn(async () => Date.now() + 5000), loadURL, executeJavaScript }
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.body.replaceChildren()
})

it('observes the visible search structure without reading values, submitting forms or visiting anything', async () => {
  const page = fixture(search)
  const form = document.querySelector('form')!
  const submit = vi.fn()
  form.addEventListener('submit', submit)
  const read = vi.spyOn(HTMLInputElement.prototype, 'value', 'get')
  const scan = await discoverEntries(page)
  expect(scan.entries).toEqual([route])
  expect(JSON.stringify(scan)).not.toContain('private')
  expect(read).not.toHaveBeenCalled()
  expect(submit).not.toHaveBeenCalled()
  expect(page.loadURL).not.toHaveBeenCalled()
})

const results = '<main><article><a href="/post/sample">示例</a></article></main>'
const scoped = '/ja/community/posts/find'
const scopedForm = search.replace('/search', scoped)
const scopedRule = { path: scoped, parameter: 'q', layout: 'article' as const }

const homeForm = '<form role="search"><input name="s" value="private"></form>'
const homeResults = '<main><section aria-label="搜索结果"><ul><li><a href="/post/a">示例</a></li></ul></section></main>'

it.each(['/', '/ja/', '/zh-CN/'])('rechecks an explicit home search before replaying %s', async path => {
  const page = fixture(homeForm)
  vi.stubGlobal('location', new URL(origin + path))
  const read = vi.spyOn(HTMLInputElement.prototype, 'value', 'get')
  const scan = await discoverEntries(page)
  expect(scan.entries).toEqual([{ path, parameter: 's' }])
  page.loadURL.mockImplementation(async url => {
    vi.stubGlobal('location', new URL(url))
    document.body.innerHTML = homeForm + homeResults
  })
  const {rule} = await probeEntry(page, scan, scan.entries[0], '选书')
  expect(rule).toEqual({path, parameter:'s', layout:'region-list'})
  expect((await replaySearch(page, rule, '历史')).ids).toEqual(['post_a'])
  expect(page.loadURL).toHaveBeenLastCalledWith(origin + path + '?s=' + encodeURIComponent('历史'))
  expect(read).not.toHaveBeenCalled()
  document.querySelector('form')!.insertAdjacentHTML('beforeend', '<input type="hidden" name="token">')
  await expect(replaySearch(page, rule, '下一本')).rejects.toThrow()
  expect(page.loadURL).toHaveBeenCalledTimes(2)
})

it('ignores unlabelled home recommendations even at a search address', async () => {
  const page = fixture(homeForm + results)
  vi.stubGlobal('location', new URL(origin + '/?s=book'))
  const link = vi.spyOn(document.querySelector('a')!, 'getAttribute')
  await expect(demonstrateSearch(page)).rejects.toThrow()
  expect(link).not.toHaveBeenCalledWith('href')
  expect(page.loadURL).not.toHaveBeenCalled()
})

it.each([homeForm.replace('name="s"', 'name="q"'), homeForm + '<form method="post"></form>',
  homeForm.replace('role="search"', 'action="/account/" role="search"')])(
  'does not offer ambiguous or unrelated home forms %#', async markup => {
    const page = fixture(markup)
    await expect(discoverEntries(page)).rejects.toThrow()
    expect(page.loadURL).not.toHaveBeenCalled()
  })

it.each([
  ['/ja/community/posts/', 'find', scoped],
  ['/forum/', 'search', '/forum/search'],
  ['/library/', 'guides/search/results', '/library/guides/search/results'],
  ['/en-US/docs/search/', '', '/en-US/docs/search/'],
  ['/', origin + '/blog/search', '/blog/search']
])('learns an exact GET form from %s with action %s and verifies it again on the result page', async (home, action, path) => {
  const page = fixture(search.replace('/search', action))
  vi.stubGlobal('location', new URL(origin + home))
  const value = vi.spyOn(HTMLInputElement.prototype, 'value', 'get')
  const scan = await discoverEntries(page)
  expect(scan.entries).toEqual([{ path, parameter: 'q' }])
  page.loadURL.mockImplementation(async url => {
    vi.stubGlobal('location', new URL(url))
    document.body.innerHTML = search.replace('action="/search"', '') + results
  })
  const { rule } = await probeEntry(page, scan, scan.entries[0], '手冲')
  expect(rule).toEqual({ ...scopedRule, path })
  expect((await demonstrateSearch(page)).rule).toEqual(rule)
  expect((await replaySearch(page, rule, '绿茶')).ids).toEqual(['post_sample'])
  expect(page.loadURL).toHaveBeenLastCalledWith(origin + path + '?q=' + encodeURIComponent('绿茶'))
  expect(value).not.toHaveBeenCalled()
})

it.each(['../search', '/ja/community/login/search', '/community/pay/search', '/forum/posts/publish',
  '/forum/posts/search?submit=1', '/forum/search#payment', '/posts/blog/search', '/docs/docs/search',
  '/forum/s', '/forum/results', '//books.example/forum/search', 'https://other.example/docs/search',
  '/forum/../search', '/forum//search', '/forum/%2Fsearch', 'search\n', 'private/search'])(
  'does not normalize a suspicious collection form into a search action %s', async action => {
    const page = fixture(search.replace('/search', action))
    vi.stubGlobal('location', new URL(origin + '/forum/'))
    await expect(discoverEntries(page)).rejects.toThrow()
    expect(page.loadURL).not.toHaveBeenCalled()
  })

it.each(['', scopedForm + scopedForm, scopedForm.replace('name="q"', 'name="kw"'),
  scopedForm.replace('<button>', '<input type="hidden" name="token"><button>'),
  scopedForm.replace(scoped, '/forum/search'), scopedForm.replace(scoped, 'https://other.example' + scoped),
  scopedForm.replace('<button>', '<button formaction="/pay">')])(
  'stops before navigation when a collection form changes during permission %#', async html => {
    const page = fixture(scopedForm)
    page.authorize.mockImplementationOnce(async () => {
      document.body.innerHTML = html

      return Date.now() + 5000
    })
    await expect(replaySearch(page, scopedRule, '茶')).rejects.toThrow()
    expect(page.authorize).toHaveBeenCalledTimes(1)
    expect(page.loadURL).not.toHaveBeenCalled()
  })

it('rejects a missing result form before reading any link or treating a copied collection URL as a lesson', async () => {
  const page = fixture(scopedForm)
  let get!: ReturnType<typeof vi.spyOn>
  page.loadURL.mockImplementationOnce(async url => {
    vi.stubGlobal('location', new URL(url))
    document.body.innerHTML = results
    get = vi.spyOn(document.querySelector('a')!, 'getAttribute')
  })
  await expect(replaySearch(page, scopedRule, '茶')).rejects.toMatchObject({ reason: 'target' })
  await expect(demonstrateSearch(page)).rejects.toThrow()
  expect(get).not.toHaveBeenCalledWith('href')
  expect(page.loadURL).toHaveBeenCalledTimes(1)
})

it('freezes an implicit or relative POST on a collection instead of following the saved GET', async () => {
  const page = fixture(scopedForm.replace(scoped, 'find').replace('<form', '<form method="POST"'))
  vi.stubGlobal('location', new URL(origin + '/ja/community/posts/'))
  await expect(replaySearch(page, scopedRule, '茶')).rejects.toMatchObject({ reason: 'method' })
  expect(page.loadURL).not.toHaveBeenCalled()
})

it('counts even an ineligible second form for the same collection during exploration', async () => {
  const page = fixture(scopedForm)
  const scan = await discoverEntries(page)
  page.authorize.mockImplementationOnce(async () => {
    document.body.insertAdjacentHTML('beforeend', scopedForm.replace('<button>', '<input type="hidden" name="token"><button>'))

    return Date.now() + 5000
  })
  await expect(probeEntry(page, scan, scan.entries[0], '公开词')).rejects.toThrow()
  expect(page.loadURL).not.toHaveBeenCalled()
})

it('does not confuse a generated input id with a private number', async () => {
  const page = fixture(search.replace('name="q"', 'name="q" id="search-field-123456789"'))
  expect((await discoverEntries(page)).entries).toEqual([route])
})

it.each([
  '<label>安全验证 · 認証コード<input name="q" type="search"></label>',
  '<span id="label">付款码</span><input name="q" type="search" aria-labelledby="label">',
  '<label for="q">One-time password</label><input name="q" id="q" type="search">',
  '<input name="q" type="search" aria-label="Card number">',
  '<input name="q" type="search" placeholder="Verification code">'
])('refuses a form that presents private input as a public search field %#', async markup => {
  const page = fixture('<form action="/search">' + markup + '</form>')
  const read = vi.spyOn(HTMLInputElement.prototype, 'value', 'get')
  await expect(discoverEntries(page)).rejects.toThrow()
  expect(read).not.toHaveBeenCalled()
  expect(page.loadURL).not.toHaveBeenCalled()
})

it('opens only the selected destination with a fresh keyword and proposes the observed layout', async () => {
  const page = fixture(search + find)
  const scan = await discoverEntries(page)
  expect(scan.entries).toEqual([route, { path: '/find', parameter: 'kw' }])
  await expect(probeEntry(page, scan, { path: '/s', parameter: 'q' }, '书')).rejects.toThrow()
  await expect(probeEntry(page, scan, scan.entries[1], '茶&publish=1')).rejects.toThrow()
  expect(page.loadURL).not.toHaveBeenCalled()
  const sample = await probeEntry(page, scan, scan.entries[1], '图 书')
  expect(page.loadURL).toHaveBeenCalledExactlyOnceWith(origin + '/find?kw=' + encodeURIComponent('图') + '+' + encodeURIComponent('书'))
  expect(sample).toEqual({ rule: { path: '/find', parameter: 'kw', layout: 'article' }, count: 1 })
})

it.each([
  search.replace('/search', 'https://other.example/search'),
  search.replace('/search', '/search?token=private'),
  search.replace('/search', '/messages'),
  search.replace('action=', 'method="post" action='),
  search.replace('action=', 'target="_blank" action='),
  search.replace('action=', 'onsubmit="return false" action='),
  search.replace('<button>', '<button formmethod="POST">'),
  search.replace('<button>', '<button formaction="/publish">'),
  search.replace('<button>', '<input type="hidden" name="token"><button>'),
  search.replace('name="q"', 'name="q" disabled'),
  search.replace('name="q"', 'name="q" readonly'),
  search.replace('<form ', '<form hidden '),
  search.replace('type="search"', 'type="text"'),
  search + '<input autocomplete="one-time-code">',
  search + '<input type="password">',
  search + '<iframe></iframe>',
  search + search,
  search + '<form></form>'.repeat(8)
])('stops on unsafe or ambiguous markup %#', async html => {
  const page = fixture(html)
  await expect(discoverEntries(page)).rejects.toThrow()
  expect(page.loadURL).not.toHaveBeenCalled()
})

it.each(['new form', 'route', 'challenge', 'extra field'])('rechecks the chosen page before navigation after %s', async change => {
  const page = fixture(search)
  const scan = await discoverEntries(page)

  if (change === 'new form') { document.body.insertAdjacentHTML('beforeend', find) }

  if (change === 'route') { vi.stubGlobal('location', new URL(origin + '/home')) }

  if (change === 'challenge') { document.body.insertAdjacentHTML('beforeend', '<dialog open></dialog>') }

  if (change === 'extra field') { document.querySelector('form')?.insertAdjacentHTML('beforeend', '<input type="hidden">') }
  await expect(probeEntry(page, scan, route, '测试')).rejects.toThrow()
  expect(page.loadURL).not.toHaveBeenCalled()
})

it.each(['/profile', '/?session=secret', '/login', '/messages', '/#auth'])('never runs the observer at %s', async path => {
  const page = fixture(search)
  vi.stubGlobal('location', new URL(origin + path))
  await expect(discoverEntries(page)).rejects.toThrow()
  expect(page.executeJavaScript).not.toHaveBeenCalled()
})

it('refuses guest-invented actions and redirected or mismatched results', async () => {
  const page = fixture(search)
  page.executeJavaScript.mockResolvedValueOnce([{ ...route, action: 'publish' }])
  await expect(discoverEntries(page)).rejects.toThrow()
  const scan = await discoverEntries(page)
  page.loadURL.mockImplementationOnce(async () => {
    vi.stubGlobal('location', new URL(origin + '/search?q=wrong'))
    document.body.innerHTML = '<main><li><a href="/post/1">x</a></li></main>'
  })
  await expect(probeEntry(page, scan, route, 'query')).rejects.toThrow()
})

it('does not select a search box positioned outside the visible window', async () => {
  const page = fixture(search)
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([
    { left: -2000, right: -1900, top: 20, bottom: 48, height: 28, width: 100 }
  ] as unknown as DOMRectList)
  await expect(discoverEntries(page)).rejects.toThrow()
})

it.each(['name="otpCode"', 'aria-label="인증번호"', 'id="cardNumber"', 'placeholder="請輸入驗證碼"',
  'name="security_code"', 'aria-label="パスワード"', 'id="input-cvv"', 'name="private_message"'])(
  'stops discovery before touching disguised credential or message fields %#', async attributes => {
    const page = fixture(search + '<input type="text" ' + attributes + '>')
    const read = vi.spyOn(HTMLInputElement.prototype, 'value', 'get')
    await expect(discoverEntries(page)).rejects.toThrow()
    expect(read).not.toHaveBeenCalled()
    expect(page.loadURL).not.toHaveBeenCalled()
  }
)

it.each([
  ['/ja/', '/ja/search', 'コーヒー'], ['/ko/home', '/ko/find', '커피'],
  ['/zh-CN/', '/zh-CN/search/results', '手冲'], ['/fr/', '/fr/search', 'café']
])('learns the localized route on %s without discarding the language', async (home, path, term) => {
  const page = fixture(search.replace('/search', path))
  vi.stubGlobal('location', new URL(origin + home))
  const scan = await discoverEntries(page)
  expect(scan.entries).toEqual([{ path, parameter: 'q' }])
  const result = await probeEntry(page, scan, scan.entries[0], term)
  expect(result.rule).toEqual({ path, parameter: 'q', layout: 'article' })
  expect(page.loadURL).toHaveBeenCalledExactlyOnceWith(origin + path + '?q=' + encodeURIComponent(term))
})

it.each(['/dm/search', '/ja/publish', '/ja/../search', '/ja/%2Fsearch', '/ja/search?send=1', '/ja/ja/search'])(
  'does not treat a path prefix as evidence of public search %s', async path => {
    const page = fixture(search.replace('/search', path))
    await expect(discoverEntries(page)).rejects.toThrow()
    expect(page.loadURL).not.toHaveBeenCalled()
  }
)

it('stops when the chosen form is replaced while waiting on the backend', async () => {
  const page = fixture(search)
  const scan = await discoverEntries(page)
  page.authorize.mockImplementation(async () => {
    document.body.innerHTML = find

    return Date.now() + 5000
  })
  await expect(probeEntry(page, scan, route, '普通关键词')).rejects.toThrow(/入口已变化/)
  expect(page.loadURL).not.toHaveBeenCalled()
})

it.each(['<input autocomplete="section-user one-time-code">', '<input autocomplete="billing cc-number">', '<div contenteditable></div>'])(
  'does not sample mixed sensitive screens %#', async extra => {
    const page = fixture(search + extra)
    await expect(discoverEntries(page)).rejects.toThrow()
  }
)

it('asks for a different demonstration when the only observation is explicit emptiness', async () => {
  const page = fixture(search)
  const scan = await discoverEntries(page)
  page.loadURL.mockImplementationOnce(async url => {
    vi.stubGlobal('location', new URL(url))
    document.body.innerHTML = '<main><p role="status" data-search-empty>没有搜索结果</p></main>'
  })
  await expect(probeEntry(page, scan, route, '测试')).rejects.toThrow(/换一个/)
})
