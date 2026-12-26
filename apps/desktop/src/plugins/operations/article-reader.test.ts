import { afterEach, expect, it, vi } from 'vitest'

import { type ArticleMode, type ArticleResponse, inspectArticle, type Preview, supportedArticle } from './article-reader'
import type { Guest } from './types'

const origin = 'https://news.example'
const path = '/post/lesson'
const recent = { search: 'search-token', ids: ['post_lesson'] }

const current: ArticleResponse = {
  session: 's'.repeat(64), revision: 5,
  article: { protocol: 1, rule: { route: 'post', layout: 'article' }, passes: 2 }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.replaceChildren()
})

function setup(mode: ArticleMode = 'read', state = current) {
  vi.stubGlobal('location', new URL(origin + path))
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{ width: 30 }] as unknown as DOMRectList)
  document.body.innerHTML = '<main><article><h1>茶</h1><p>用温水冲泡茶叶，依次记录用水比例、浸泡时间和最后的颜色。</p></article></main>'
  const sample = vi.fn((element: Element) => element.textContent)

  for (const node of document.querySelectorAll('h1,p')) {
    Object.defineProperty(node, 'innerText', { get: () => sample(node) })
  }

  const executeJavaScript = vi.fn(async (script: string) => (0, eval)(script))
  const guest = Object.assign(new EventTarget(), { executeJavaScript, getURL: () => location.href, capturePage: vi.fn() }) as unknown as Guest
  const assertCurrent = vi.fn()

  const api = vi.fn(async (action: string, _fields: Record<string, unknown>): Promise<ArticleResponse> => {
    if (action === 'article_begin') {return { ...state, mode, attempt: 'token', expires: Date.now() / 1000 + 5 }}

    return { ...state, preview: 'saved' }
  })

  const inspect = (preview?: Preview) =>
    inspectArticle({ guest, origin, site: 'news', assertCurrent }, recent, mode, state, api, preview)

  return { inspect, sample, guest, api, executeJavaScript, assertCurrent }
}

it.each(['teach', 'trial'] as const)('never reads strings during %s', async mode => {
  const { inspect, sample, api } = setup(mode)
  await inspect()
  expect(sample).not.toHaveBeenCalled()
  expect(api).toHaveBeenCalledWith('article_finish', expect.objectContaining({ layout: 'article', digest: '' }))
})

it.each(['settle', 'revoke', 'expire', 'navigate', 'changing', 'sensitive'])('waits for a stable article and renews permission before sampling on %s', async kind => {
  const state = { ...current, article: { ...current.article!, wait_for_body: true } }
  const { inspect, sample, api, guest } = setup('read', state)
  const line = document.querySelector('p')!
  const final = '这是延迟加载完成后才能看到的最终正文，包含完整的公开资料。'
  vi.useFakeTimers()

  try {
    const permit = { ...state, mode: 'read' as const, attempt: 'token', expires: Date.now() / 1000 + 5 }
    api.mockImplementation(async action => {
      if (action === 'article_begin') { return { ...permit, phase: 'ready' } }

      if (action === 'article_observe') {
        if (kind === 'revoke') { throw new Error('已停用') }

        if (kind === 'expire') { return { ...permit, phase: 'observe', expires: Date.now() / 1000 } }

        return { ...permit, phase: 'observe' }
      }

      return { ...state, preview: 'token' }
    })
    setTimeout(() => { line.firstChild!.nodeValue = final + '未完成' }, 160)
    setTimeout(() => { line.firstChild!.nodeValue = final }, 430)

    if (kind === 'navigate') { setTimeout(() => guest.dispatchEvent(new Event('did-navigate-in-page')), 180) }

    if (kind === 'sensitive') { setTimeout(() => document.body.insertAdjacentHTML('beforeend', '<input type="password">'), 220) }

    if (kind === 'changing') { setInterval(() => { line.firstChild!.nodeValue += '改' }, 110) }

    const check = kind === 'settle'
      ? expect(inspect()).resolves.toMatchObject({ preview: { text: final } })
      : expect(inspect()).rejects.toThrow()

    await vi.advanceTimersByTimeAsync(3400)
    await check
    expect(sample.mock.calls.length).toBe(kind === 'settle' ? 2 : 0)
    expect(api.mock.calls.at(-1)?.[0]).toBe(kind === 'settle' ? 'article_finish' : 'cancel')
    expect(api.mock.calls.some(([action]) => action === 'article_observe')).toBe(['settle', 'revoke', 'expire'].includes(kind))
    expect(JSON.stringify(api.mock.calls)).not.toContain('最终正文')
  } finally {
    vi.clearAllTimers()
    vi.useRealTimers()
  }
})

it.each(['main', 'article', 'p'])('never reads a stale article when %s is loading', async selector => {
  const { inspect, sample, api } = setup()
  document.querySelector(selector)!.setAttribute('aria-busy', 'true')
  await expect(inspect()).rejects.toThrow(/公开正文/)
  expect(sample).not.toHaveBeenCalled()
  expect(api.mock.calls.map(([action]) => action)).toEqual(['article_begin', 'cancel'])
})

function wrapArticle() {
  const article = document.querySelector('article')!
  const header = document.createElement('header')
  const body = document.createElement('div')
  body.setAttribute('itemprop', 'articleBody')
  header.append(article.querySelector('h1')!)
  body.append(article.querySelector('p')!)
  article.replaceChildren(header, body)

  return article
}

const author = '<a rel="author" href="/profile/shop">咖啡工作室</a>'
const stamp = '<time itemprop="datePublished" datetime="2026-01-10T23:30:00-07:00">1 月 10 日</time>'

it.each([
  ['public', author + stamp, true, true],
  ['conflicting', author + author + stamp + stamp, false, false],
  ['unmarked nickname', '<span>shop</span>' + stamp, false, true],
  ['off site', author.replace('/profile/', 'https://other.example/profile/') + stamp, false, true],
  ['private data', author.replace('shop', '123456') + stamp.replace('-07:00', ''), false, false],
  ['hidden', '<div hidden>' + author + '</div>' + stamp.replace('<time', '<time hidden'), false, false],
  ['modified only', author + stamp.replace('datePublished', 'dateModified'), true, false],
  ['unrelated header', '<header>' + author + stamp + '</header>', false, false],
  ['unrelated', '<aside>' + author + stamp + '</aside>', false, false]
] as const)('rechecks %s metadata only after a separate grant and never sends raw author or text', async (_, html, account, day) => {
  const { inspect, api, executeJavaScript } = setup()
  document.querySelector('article')!.insertAdjacentHTML('beforeend', html)
  const result = await inspect()
  expect(result.preview).toBeDefined()
  expect(await executeJavaScript.mock.results[0].value).not.toHaveProperty('author')
  api.mockClear()
  api.mockImplementation(async action => action === 'article_byline_begin'
    ? { ...current, mode: 'read', attempt: 'new-attempt', challenge: 'a'.repeat(32), expires:Date.now()/1000+5 }
    : { ...current, web_check: {state:'same', observed_at:'2026-02-02T00:00:00Z', byline:{author:'unknown',day:'unknown'}} })
  await inspect(result.preview)
  expect(api.mock.calls.map(([action]) => action)).toEqual(['article_byline_begin', 'article_byline_finish'])
  const fields = api.mock.calls[1][1]
  expect(fields.author).toEqual(account ? expect.stringMatching(/^[0-9a-f]{64}$/) : '')
  expect(fields.published).toBe(day ? '2026-01-10T23:30:00-07:00' : '')
  expect(JSON.stringify([api.mock.calls, await executeJavaScript.mock.results[1].value])).not.toMatch(/shop|咖啡工作室|冲泡|"123456"/)
})

it('stops before a second article sample if the signed-in profile changed while waiting for the read permit', async () => {
  const { guest, sample, inspect, api, assertCurrent } = setup()
  const {preview} = await inspect()
  document.body.insertAdjacentHTML('afterbegin','<nav><a href="https://news.example/profile/shop">我的主页</a></nav>')
  const ready = { ...current, article: {...current.article!,wait_for_body:true} }
  sample.mockClear()
  api.mockClear()
  const permit = { ...ready, mode:'read' as const,attempt:'draft-read', expires:Date.now()/1000+5 }
  api.mockImplementation(async (action,fields)=>{
    if(action==='article_draft_begin') {
      expect(fields.principal).toMatch(/^[a-f0-9]{64}$/)

      return {...permit,phase:'ready'}
    }

    if(action==='article_observe') {
      document.querySelector('nav a')!.setAttribute('href','https://news.example/profile/other')

      return {...permit,phase:'observe', challenge:'c'.repeat(32), draft_principal:api.mock.calls[0][1].principal as string}
    }

    return ready
  })
  await expect(inspectArticle({guest,origin,site:'manual-example',assertCurrent}, recent, 'read',ready,api,
    {...preview!,draft:true})).rejects.toThrow(/账号/)
  expect(api.mock.calls.map(([action])=>action)).toEqual(['article_draft_begin','article_observe','cancel'])
  expect(JSON.stringify(api.mock.calls)).not.toMatch(/shop|other|冲泡/)
  expect(sample).not.toHaveBeenCalled()
})

it('drops a byline response if the page words were replaced after the preview', async () => {
  const { inspect, api } = setup()
  const { preview } = await inspect()
  api.mockClear()
  api.mockImplementation(async () => ({...current, mode:'read', attempt:'again', challenge:'a'.repeat(32), expires:Date.now()/1000+5}))
  document.querySelector('p')!.textContent = '这是另外一篇文章，截取的标题相同也不能沿用前一次核对。'
  await expect(inspect(preview)).rejects.toThrow()
  expect(api.mock.calls.map(([action]) => action)).toEqual(['article_byline_begin', 'cancel'])
})

const structured: ArticleResponse = {
  ...current, article: { protocol: 2, rule: { route: 'post', layout: 'article-body' }, passes: 2 }
}

const variants = ['article-header', 'article-title-body', 'main-header', 'main-title-body', 'main-header-body'] as const

function positionBlocks(layout: typeof variants[number]) {
  const article = wrapArticle()

  if (!layout.includes('header')) { article.querySelector('header')!.replaceWith(article.querySelector('h1')!) }

  if (!layout.endsWith('body')) { article.querySelector('div')!.replaceWith(article.querySelector('p')!) }

  if (layout.startsWith('main')) { article.replaceWith(...article.children) }
}

it.each(variants)('learns %s without exporting text until the matching new layout is verified', async layout => {
  const state = { ...current, article: { protocol: 3, rule: { route: 'post', layout }, passes: 2, layouts: [layout] } }
  expect(supportedArticle({ ...state.article, protocol: 2 })).toBe(false)
  const demo = setup('teach', { ...current, article: { protocol: 1, layouts: [layout] } })
  positionBlocks(layout)
  await demo.inspect()
  expect(demo.sample).not.toHaveBeenCalled()
  expect(demo.api).toHaveBeenLastCalledWith('article_finish', expect.objectContaining({ layout, digest: '' }))
  const read = setup('read', state)
  positionBlocks(layout)
  expect((await read.inspect()).preview?.text).toContain('浸泡时间')
  expect(read.sample).toHaveBeenCalledTimes(2)
  expect(JSON.stringify(read.api.mock.calls)).not.toContain('浸泡时间')
})

it('never offers a new header layout to an older service or reads it on a previous grant', async () => {
  const demo = setup('teach', structured)
  positionBlocks('article-header')
  await expect(demo.inspect()).rejects.toThrow(/更新/)
  expect(demo.api.mock.calls.map(([action]) => action)).toEqual(['article_begin', 'cancel'])
  const read = setup('read', structured)
  positionBlocks('article-title-body')
  await read.inspect()
  expect(read.sample).not.toHaveBeenCalled()
  expect(read.api).toHaveBeenLastCalledWith('article_finish', expect.objectContaining({ layout: 'changed', digest: '' }))
})

it('reports drift in the older vocabulary if a trial now finds a new header layout', async () => {
  const { inspect, api, sample } = setup('trial', { ...current, article: { ...current.article!, passes: 1 } })
  positionBlocks('article-header')
  await inspect()
  expect(sample).not.toHaveBeenCalled()
  expect(api).toHaveBeenLastCalledWith('article_finish', expect.objectContaining({ layout: 'changed', digest: '' }))
})

it.each(['<header>旁注</header>', '<aside itemprop="articleBody"></aside>', '<div><p>另一篇</p></div>'])(
  'does not learn a main header with conflicting structure %s', async extra => {
    const demo = setup('teach', { ...current, article: { protocol: 1, layouts: ['main-header'] } })
    positionBlocks('main-header')
    document.querySelector('main')!.insertAdjacentHTML('beforeend', extra)
    await demo.inspect()
    expect(demo.sample).not.toHaveBeenCalled()
    expect(demo.api).toHaveBeenLastCalledWith('article_finish', expect.objectContaining({ layout: 'changed', digest: '' }))
  })

it.each(['teach', 'trial', 'read'] as const)('stops before %s when the selected article now carries a promotion', async mode => {
  const { inspect, sample, api, executeJavaScript } = setup(mode, structured)
  const article = wrapArticle()
  article.querySelector('header')!.insertAdjacentHTML('afterbegin', '<span aria-label="广告"></span>')
  await expect(inspect()).rejects.toThrow()
  expect(sample).not.toHaveBeenCalled()
  expect(await executeJavaScript.mock.results[0].value).toBeNull()
  expect(api.mock.calls.map(([action]) => action)).toEqual(['article_begin', 'cancel'])
})

it('keeps an existing plain article grant separate from a marked article body', async () => {
  const { inspect, sample, api } = setup()
  wrapArticle()
  await inspect()
  expect(sample).not.toHaveBeenCalled()
  expect(api).toHaveBeenLastCalledWith('article_finish', expect.objectContaining({ layout: 'changed', digest: '' }))
})

it('does not send a marked body candidate to an older service', async () => {
  const { inspect, sample, api } = setup('teach')
  wrapArticle()
  await expect(inspect()).rejects.toThrow(/不支持分区正文/)
  expect(sample).not.toHaveBeenCalled()
  expect(api.mock.calls.map(([action]) => action)).toEqual(['article_begin', 'cancel'])
})

it('keeps a direct paragraph with articleBody metadata on its original layout', async () => {
  const { inspect } = setup()
  document.querySelector('p')!.setAttribute('itemprop', 'articleBody')
  expect((await inspect()).preview?.text).toContain('浸泡时间')
})

it('only previews the title and paragraphs of a verified marked body', async () => {
  const { inspect, sample } = setup('read', structured)
  wrapArticle()
  expect((await inspect()).preview?.text).toContain('浸泡时间')
  expect(sample).toHaveBeenCalledTimes(2)
})

it.each(['<p>旁注</p>', '<section itemprop="articleBody"></section>', '<header><h1>第二个标题</h1></header>'])(
  'stops before sampling an ambiguous marked body with %s', async extra => {
    const { inspect, sample, api } = setup('read', structured)
    wrapArticle().insertAdjacentHTML('beforeend', extra)
    expect((await inspect()).preview).toBeUndefined()
    expect(sample).not.toHaveBeenCalled()
    expect(api).toHaveBeenLastCalledWith('article_finish', expect.objectContaining({ layout: 'changed', digest: '' }))
  })

it('sends only a digest until explicit approval of the preview', async () => {
  const { inspect, api } = setup()
  expect((await inspect()).preview?.text).toContain('浸泡时间')
  expect(api).toHaveBeenCalledWith('article_finish', expect.objectContaining({ digest: expect.stringMatching(/^[a-f0-9]{64}$/) }))
  expect(JSON.stringify(api.mock.calls)).not.toContain('浸泡时间')
})

it.each(['認証コード：４２７８５１', '비밀번호: LessonFixture', '私訊內容', 'Direct message: lesson fixture',
  'Security code: 479', 'ＯＴＰ ６５４３２１', 'passcode: sample', '卡号 ４１１１　１１１１　１１１１　１１１１'])(
  'keeps private multilingual content inside the embedded page %#', async sample => {
    const { inspect, api, executeJavaScript, guest } = setup()
    document.querySelector('p')!.textContent += sample
    await expect(inspect()).rejects.toThrow(/敏感/)
    expect(guest.capturePage).not.toHaveBeenCalled()
    expect(await executeJavaScript.mock.results[0].value).toBeNull()
    expect(api).toHaveBeenLastCalledWith('cancel', { revision: 5, attempt: 'token' })
    expect(JSON.stringify(api.mock.calls)).not.toContain(sample)
  }
)

it('independently rejects a guest result containing a private code before submitting a preview digest', async () => {
  const { inspect, api, executeJavaScript } = setup()
  executeJavaScript.mockResolvedValueOnce({ layout: 'article', title: '资料', text: '这是模拟网页返回的一条信息，登录認証コード ４２７８５１。' })
  await expect(inspect()).rejects.toThrow(/敏感/)
  expect(api.mock.calls.map(([action]) => action)).toEqual(['article_begin', 'cancel'])
})

it('never samples an identical layout authorized for a different language', async () => {
  const { inspect, api, executeJavaScript } = setup()
  api.mockResolvedValueOnce({ ...current, mode: 'read', attempt: 'mismatch', expires: Date.now() / 1000 + 5,
    article: { ...current.article!, rule: { route: 'ja/post', layout: 'article' } } })
  await expect(inspect()).rejects.toThrow(/授权已变化/)
  expect(executeJavaScript).not.toHaveBeenCalled()
  expect(api).toHaveBeenLastCalledWith('cancel', { revision: 5, attempt: 'mismatch' })
})

it.each(['<input type="password">', '<input autocomplete="one-time-code">', '<input autocomplete="cc-number">',
  '<section data-private>私信</section>', '<iframe></iframe>', '<textarea></textarea>', '<form method="post"></form>'])(
  'cancels before reading any text near %s', async markup => {
    const { inspect, api, sample } = setup()
    document.body.insertAdjacentHTML('beforeend', markup)
    await expect(inspect()).rejects.toThrow(/敏感/)
    expect(sample).not.toHaveBeenCalled()
    expect(api).toHaveBeenLastCalledWith('cancel', { revision: 5, attempt: 'token' })
  })

it.each(['/dm/lesson', '/post/private', '/post/lesson?secret=1', '/post/lesson#frag', '@other.example/post/lesson'])(
  'rejects an unrelated or annotated URL before requesting access %s', async suffix => {
    const { inspect, api, executeJavaScript } = setup()
    vi.stubGlobal('location', new URL(origin + suffix))
    await expect(inspect()).rejects.toThrow()
    expect(api).not.toHaveBeenCalled()
    expect(executeJavaScript).not.toHaveBeenCalled()
  })

it('does not extract after a same-address navigation during permit delivery', async () => {
  const { api, guest, executeJavaScript, inspect } = setup()
  api.mockImplementationOnce(async () => {
    guest.dispatchEvent(new Event('did-start-navigation'))

    return { ...current, mode: 'read', attempt: 'delayed', expires: Date.now() / 1000 + 5 }
  })
  await expect(inspect()).rejects.toThrow(/变化/)
  expect(executeJavaScript).not.toHaveBeenCalled()
  expect(api).toHaveBeenLastCalledWith('cancel', { revision: 5, attempt: 'delayed' })
})

it('revokes during a stalled page read and discards its late response', async () => {
  const { guest, executeJavaScript, api, assertCurrent } = setup()
  const controller = new AbortController()
  let finish!: (result: unknown) => void
  executeJavaScript.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
  const request = inspectArticle({ guest, origin, site: 'news', signal: controller.signal, assertCurrent }, recent, 'read', current, api)
  await vi.waitFor(() => expect(executeJavaScript).toHaveBeenCalledOnce())
  controller.abort()
  expect(api).toHaveBeenLastCalledWith('cancel', { revision: 5, attempt: 'token' })
  finish({ layout: 'article', title: '延迟', text: '测试' })
  await expect(request).rejects.toThrow(/变化/)
  expect(api).toHaveBeenCalledTimes(2)
})

it('does not show a late preview after the authorization is withdrawn', async () => {
  const { inspect, api } = setup()
  api.mockResolvedValueOnce({ ...current, mode: 'read', attempt: 'token', expires: Date.now() / 1000 + 5 })
    .mockRejectedValueOnce(new Error('账号已变更'))
  await expect(inspect()).rejects.toThrow(/账号已变更/)
  expect(api).toHaveBeenLastCalledWith('cancel', { revision: 5, attempt: 'token' })
})
