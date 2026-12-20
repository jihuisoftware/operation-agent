import { runReadSearch } from './read-search'
import type { Guest } from './types'

export interface SearchEntry {
  path: string
  parameter: string
}

export interface SearchRule extends SearchEntry {
  layout: 'article' | 'list'
}

export interface LessonPage {
  guest: Guest
  origin: string
  site: string
  assertCurrent: () => void
  signal?: AbortSignal
}

export type SearchPhase = 'navigate' | 'observe'
export interface AuthorizedPage extends LessonPage {
  authorize: (phase: SearchPhase) => Promise<number>
}

export interface SearchPermit {
  revision: number
  session?: string
  attempt?: string
  guard_version?: number
  phase?: SearchPhase
  expires?: number
  paused?: boolean
  blocked?: keyof typeof driftLabels
}

export const driftLabels = {
  method: '原搜索入口已改为提交表单',
  layout: '结果布局变化',
  ambiguous: '无法确认唯一的结果列表',
  target: '网址或关键词与规则不符'
}

export class SearchDrift extends Error {
  constructor(readonly reason: keyof typeof driftLabels) {
    super(driftLabels[reason])
  }
}

export class SearchInterrupted extends Error {
  constructor(message: string, readonly reason: 'blocked' | 'failed' = 'blocked') {
    super(message)
  }
}

class UnexpectedPage extends SearchInterrupted {}

export function authorizedPage(reader: LessonPage, permit: SearchPermit,
  api: (action: 'gate', fields: Record<string, unknown>) => Promise<SearchPermit>): AuthorizedPage {
  const { attempt, revision, session } = permit

  if (permit.guard_version !== 1 || !attempt || !session || !/^[a-f0-9]{64}$/.test(session)) {
    throw new SearchInterrupted('请更新运营后端再开始搜索')
  }

  return { ...reader, authorize: async phase => {
    const started = performance.now()
    const result = await api('gate', { revision, attempt, phase })
    reader.assertCurrent()

    if (result.attempt !== attempt || result.phase !== phase || result.revision !== revision || result.session !== session ||
      result.paused || result.blocked || typeof result.expires !== 'number' || !Number.isFinite(result.expires) ||
      result.expires * 1000 <= Date.now() || performance.now() - started >= 5000) {
      throw new SearchInterrupted('本次许可已失效，请重新确认搜索')
    }

    return result.expires * 1000
  } }
}

const languages = ['zh', 'zh-CN', 'zh-TW', 'zh-Hans', 'zh-Hant', 'ja', 'ja-JP', 'ko', 'ko-KR',
  'en', 'en-US', 'en-GB', 'fr', 'de', 'es', 'pt', 'pt-BR', 'it']

const prefixes = ['', ...languages.map(language => '/' + language)]

export const homes = prefixes.flatMap(prefix => [prefix + '/', prefix + '/home'])
export const paths = prefixes.flatMap(prefix =>
  ['/search', '/search/', '/find', '/results', '/s', '/search/results'].map(path => prefix + path))
export const parameters = ['q', 'query', 'keyword', 'search', 'kw', 's']

export function validKeyword(value: string) {
  return /^[a-zA-Z0-9À-ÖØ-öø-ſ一-鿿ぁ-ゖァ-ヺー가-힣 ]{1,40}$/u.test(value.trim().normalize('NFC'))
}

export function validateRule(rule: SearchRule) {
  if (!rule || !paths.includes(rule.path) || !parameters.includes(rule.parameter) ||
    !['article', 'list'].includes(rule.layout) || Object.keys(rule).length !== 3) {
    throw new Error('搜索规则无效，请停用后重新示范')
  }
}

export function locationOf(page: LessonPage, home = false) {
  page.assertCurrent()
  const url = new URL(page.guest.getURL())

  if (url.protocol !== 'https:' || url.origin !== page.origin || url.username || url.password || url.hash) {
    throw new UnexpectedPage('页面已离开授权站点或含有敏感参数，请返回原平台')
  }

  if (home && homes.includes(url.pathname) && !url.search) { return url }
  const entries = [...url.searchParams]

  if (!paths.includes(url.pathname) || entries.length !== 1 || !parameters.includes(entries[0][0]) || !validKeyword(entries[0][1])) {
    throw new UnexpectedPage('请在平台内搜索普通词语，结果页需使用单个公开搜索参数')
  }

  return url
}

// Executed only after an explicit foreground request. Never return text, form
// values, query strings or page-selected scripts to the renderer.
function visibleResult(node: Element) {
  if (node.closest('[hidden],[aria-hidden="true" i],[inert]') ||
    !Array.from(node.getClientRects()).some(rect => rect.width > 0 && rect.height > 0)) { return false }

  for (let parent: Element | null = node; parent; parent = parent.parentElement) {
    const style = getComputedStyle(parent)

    if (style.visibility !== 'visible' || style.opacity === '0' || style.contentVisibility === 'hidden') { return false }
  }

  return true
}

function visibleLink(link: Element, origin: string) {
  const target = new URL(link.getAttribute('href')!, location.href)
  const match = target.pathname.match(/^\/(article|post|item|note|story|docs|p)\/([a-zA-Z0-9_-]{1,80})\/?$/)

  if (target.origin !== origin || target.search || target.hash || target.username || target.password || !match) { return }

  return match[1] + '_' + match[2]
}

export function publicContext(expectedOrigin: string, path: string, checkForms = true) {
  return location.origin === expectedOrigin && location.pathname === path && !location.hash &&
    (!checkForms || !document.querySelector('form[method="post" i],[formmethod="post" i]')) && !document.querySelector(
    'base,iframe,dialog[open],[role="dialog"],[contenteditable]:not([contenteditable="false" i]),' +
    'textarea,[role="log"],[data-private],[data-sensitive],[data-captcha],input[type="password"],' +
    'input[type="email"],input[type="tel"],input[autocomplete~="username" i],input[autocomplete~="current-password" i],' +
    'input[autocomplete~="new-password" i],input[autocomplete~="one-time-code" i],input[autocomplete*="cc-" i]'
  )
}

function formRisk(expectedOrigin: string, path: string, route: string) {
  // Only inspect method and destination metadata. Never click a control or read field values.
  if (route) {
    const actions = [route, expectedOrigin + route]

    const forms = document.querySelectorAll('form')

    if (forms.length > 8) { return 'blocked' }

    for (const form of forms) {
      const target = form.getAttribute('action') ?? path
      const post = form.matches('[method="post" i]')

      if (post && actions.includes(target)) { return 'method' }

      const overrides = form.querySelectorAll('[formaction],[formmethod]')

      if (overrides.length > 8) { return 'blocked' }

      for (const button of overrides) {
        if ((post || button.matches('[formmethod="post" i]')) &&
          actions.includes(button.getAttribute('formaction') ?? target)) { return 'method' }
      }
    }
  }

  return document.querySelector('form[method="post" i],[formmethod="post" i]') ? 'blocked' : 'safe'
}

function publicResults(expectedOrigin: string, path: string, inspect: boolean, publicLink: typeof visibleLink,
  allowed: typeof publicContext, route: string, classify: typeof formRisk, visible: typeof visibleResult) {
  if (!allowed(expectedOrigin, path, false)) { return null }
  const risk = classify(expectedOrigin, path, route)

  if (risk !== 'safe') { return risk === 'method' ? { unsafe: true } : null }

  const roots = document.querySelectorAll('main,[role="main"]')

  if (roots.length > 1) { return { ambiguous: true } }

  if (!inspect) { return { safe: true } }

  if (!roots.length) { return { ambiguous: true } }
  const root = roots[0]
  const articles = root.querySelectorAll('article a[href]')
  const items = root.querySelectorAll('li a[href],[role="listitem"] a[href]')
  const empty = root.querySelectorAll('[role="status"][data-search-empty]')

  const layouts = [articles, items, empty].filter(group => group.length)

  if (layouts.length !== 1) { return { ambiguous: true } }

  if (empty.length) {
    return empty.length === 1 && visible(empty[0]) ? { layout: 'empty', ids: [] } : { ambiguous: true }
  }

  const links = articles.length ? articles : items
  const ids = new Set<string>()

  for (const link of Array.from(links).slice(0, 50)) {
    if (!visible(link)) { continue }
    const identifier = publicLink(link, expectedOrigin)

    if (identifier) { ids.add(identifier) }

    if (ids.size === 5) { break }
  }

  return ids.size ? { layout: articles.length ? 'article' : 'list', ids: [...ids] } : { ambiguous: true }
}

async function observe(page: LessonPage, inspect: boolean, route = '') {
  const url = locationOf(page, !inspect)

  const args = [JSON.stringify(page.origin), JSON.stringify(url.pathname), inspect, visibleLink.toString(),
    publicContext.toString(), JSON.stringify(route), formRisk.toString(), visibleResult.toString()]

  const result = await page.guest.executeJavaScript(`(${publicResults.toString()})(${args.join(',')})`).catch(() => {
    throw new SearchInterrupted('当前页面无法读取，请返回公开搜索页再试', 'failed')
  })

  if (!result || locationOf(page, !inspect).href !== url.href) {
    throw new SearchInterrupted('页面发生变化、存在敏感操作或找不到唯一的公开结果列表，已停止')
  }

  if (result.unsafe) { throw new SearchDrift('method') }

  if (result.ambiguous) { throw new SearchDrift('ambiguous') }

  return { url, result }
}

function resultIds(result: unknown) {
  const sample = result as { layout?: unknown; ids?: unknown }

  if (!Array.isArray(sample.ids) || sample.ids.length > 5 ||
    sample.ids.some(id => typeof id !== 'string' || !/^[a-zA-Z0-9_-]{1,100}$/.test(id)) ||
    (sample.layout === 'empty') !== (sample.ids.length === 0)) { throw new SearchInterrupted('搜索结果格式异常', 'failed') }

  return sample.ids as string[]
}

export async function demonstrateSearch(page: LessonPage) {
  const { url, result } = await observe(page, true)

  if (result.layout === 'empty') { throw new Error('没有可用于学习的结果，请换一个公开关键词后再试') }
  const rule: SearchRule = { path: url.pathname, parameter: [...url.searchParams.keys()][0], layout: result.layout }
  validateRule(rule)

  return { rule, count: resultIds(result).length }
}

async function verifyResult(page: LessonPage, rule: SearchRule, keyword: string) {
  try {
    const url = locationOf(page)

    if (url.pathname !== rule.path || url.searchParams.get(rule.parameter) !== keyword) {
      throw new SearchDrift('target')
    }

    const { result } = await observe(page, true, rule.path)

    if (result.layout !== rule.layout && result.layout !== 'empty') { throw new SearchDrift('layout') }

    return resultIds(result)
  } catch (error) {
    if (error instanceof UnexpectedPage) { throw new SearchDrift('target') }
    throw error
  }
}

async function checkPhase(page: AuthorizedPage, phase: SearchPhase, recheck?: () => Promise<void>) {
  page.assertCurrent()
  const url = page.guest.getURL()
  let changed = false

  const invalidate = () => { changed = true }
  const events = ['did-start-navigation', 'did-navigate-in-page']

  for (const event of events) { page.guest.addEventListener(event, invalidate) }

  const started = performance.now()

  const check = (expires: number) => {
    page.assertCurrent()

    if (changed || page.guest.getURL() !== url || page.guest.isLoadingMainFrame?.()) {
      throw new SearchInterrupted('核对期间网页已变化，请重新确认')
    }

    if (!Number.isFinite(expires) || Date.now() >= expires || performance.now() - started >= 5000) {
      throw new SearchInterrupted('本次许可已失效，请重新确认搜索')
    }
  }

  try {
    const expires = await page.authorize(phase)
    check(expires)

    // The site may replace an entry or show a challenge without navigating.
    if (recheck) {
      await recheck()
      check(expires)
    }
  } finally {
    for (const event of events) { page.guest.removeEventListener(event, invalidate) }
  }
}

export async function navigateSearch(page: AuthorizedPage, entry: SearchEntry, keyword: string, recheck: () => Promise<void>) {
  if (!paths.includes(entry.path) || !parameters.includes(entry.parameter) || !validKeyword(keyword)) {
    throw new Error('搜索路径或关键词无效')
  }

  const target = new URL(entry.path, page.origin)
  target.searchParams.set(entry.parameter, keyword.trim())
  await checkPhase(page, 'navigate', recheck)
  page.assertCurrent()
  const stop = () => page.guest.stop?.()
  page.signal?.addEventListener('abort', stop, { once: true })

  try { await page.guest.loadURL(target.href) } catch {
    throw new SearchInterrupted('搜索页未能打开，请检查连接和平台地址', 'failed')
  } finally {
    page.signal?.removeEventListener('abort', stop)
  }

  await checkPhase(page, 'observe')
}

export async function replaySearch(page: AuthorizedPage, rule: SearchRule, word: string) {
  validateRule(rule)

  if (!validKeyword(word)) { throw new Error('请使用不超过 40 字的公开关键词，仅含中日韩文字、常用拉丁字母、数字或空格') }

  return runReadSearch({ keyword: word, limit: 5 }, {
    platform: page.site,
    assertCurrent: page.assertCurrent,
    search: async ({ keyword }) => {
      const check = async () => {
        const { result: before } = await observe(page, false, rule.path)

        if (before.safe !== true) { throw new SearchInterrupted('页面状态不明，已停止') }
      }

      await check()
      await navigateSearch(page, rule, keyword, check)

      return verifyResult(page, rule, keyword)
    }
  })
}
