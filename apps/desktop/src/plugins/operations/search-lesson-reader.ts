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

export const driftLabels = {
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

export const paths = ['/search', '/search/', '/find', '/results', '/s', '/search/results']
export const parameters = ['q', 'query', 'keyword', 'search', 'kw', 's']

export function validKeyword(value: string) {
  return /^[a-zA-Z0-9一-鿿 ]{1,40}$/.test(value.trim())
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

  if (home && ['/', '/home'].includes(url.pathname) && !url.search) { return url }
  const entries = [...url.searchParams]

  if (!paths.includes(url.pathname) || entries.length !== 1 || !parameters.includes(entries[0][0]) || !validKeyword(entries[0][1])) {
    throw new UnexpectedPage('请在平台内搜索普通词语，结果页需使用单个公开搜索参数')
  }

  return url
}

// Executed only after an explicit foreground request. Never return text, form
// values, query strings or page-selected scripts to the renderer.
function visibleLink(link: Element, origin: string) {
  if (link.closest('[hidden],[aria-hidden="true"],[inert]') || !link.getClientRects().length ||
    getComputedStyle(link).visibility !== 'visible') { return }

  const target = new URL(link.getAttribute('href')!, location.href)
  const match = target.pathname.match(/^\/(article|post|item|note|story|docs|p)\/([a-zA-Z0-9_-]{1,80})\/?$/)

  if (target.origin !== origin || target.search || target.hash || target.username || target.password || !match) { return }

  return match[1] + '_' + match[2]
}

export function publicContext(expectedOrigin: string, path: string) {
  return location.origin === expectedOrigin && location.pathname === path && !location.hash && !document.querySelector(
    'iframe,dialog[open],[role="dialog"],[contenteditable]:not([contenteditable="false" i]),input[type="password"],input[autocomplete~="one-time-code" i],input[autocomplete*="cc-" i],[data-captcha],form[method="post" i]'
  )
}

function publicResults(expectedOrigin: string, path: string, inspect: boolean, publicLink: typeof visibleLink, allowed: typeof publicContext) {
  if (!allowed(expectedOrigin, path)) { return null }

  const roots = document.querySelectorAll('main,[role="main"]')

  if (roots.length > 1) { return { ambiguous: true } }

  if (!inspect) { return { safe: true } }

  if (!roots.length) { return { ambiguous: true } }
  const root = roots[0]
  const articles = root.querySelectorAll('article a[href]')
  const items = root.querySelectorAll('li a[href],[role="listitem"] a[href]')
  const empty = Boolean(root.querySelector('[role="status"][data-search-empty]'))

  if ((articles.length && items.length) || (empty && (articles.length || items.length))) { return { ambiguous: true } }

  if (empty) { return { layout: 'empty', ids: [] } }
  const links = articles.length ? articles : items
  const ids = new Set<string>()

  for (const link of Array.from(links).slice(0, 50)) {
    const identifier = publicLink(link, expectedOrigin)

    if (identifier) { ids.add(identifier) }

    if (ids.size === 5) { break }
  }

  return ids.size ? { layout: articles.length ? 'article' : 'list', ids: [...ids] } : { ambiguous: true }
}

async function observe(page: LessonPage, inspect: boolean) {
  const url = locationOf(page, !inspect)

  const result = await page.guest.executeJavaScript(`(${publicResults.toString()})(${JSON.stringify(page.origin)},${JSON.stringify(url.pathname)},${inspect},${visibleLink.toString()},${publicContext.toString()})`).catch(() => {
    throw new SearchInterrupted('当前页面无法读取，请返回公开搜索页再试', 'failed')
  })

  if (!result || locationOf(page, !inspect).href !== url.href) {
    throw new SearchInterrupted('页面发生变化、存在敏感操作或找不到唯一的公开结果列表，已停止')
  }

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
    const { url, result } = await observe(page, true)

    if (url.pathname !== rule.path || url.searchParams.get(rule.parameter) !== keyword) {
      throw new SearchDrift('target')
    }

    if (result.layout !== rule.layout && result.layout !== 'empty') { throw new SearchDrift('layout') }

    return resultIds(result)
  } catch (error) {
    if (error instanceof UnexpectedPage) { throw new SearchDrift('target') }
    throw error
  }
}

export async function navigateSearch(page: LessonPage, entry: SearchEntry, keyword: string) {
  if (!paths.includes(entry.path) || !parameters.includes(entry.parameter) || !validKeyword(keyword)) {
    throw new Error('搜索路径或关键词无效')
  }

  const target = new URL(entry.path, page.origin)
  target.searchParams.set(entry.parameter, keyword.trim())
  page.assertCurrent()
  const stop = () => page.guest.stop?.()
  page.signal?.addEventListener('abort', stop, { once: true })

  try { await page.guest.loadURL(target.href) } catch {
    throw new SearchInterrupted('搜索页未能打开，请检查连接和平台地址', 'failed')
  } finally {
    page.signal?.removeEventListener('abort', stop)
  }
}

export async function replaySearch(page: LessonPage, rule: SearchRule, word: string) {
  validateRule(rule)

  if (!validKeyword(word)) { throw new Error('请使用不超过 40 字的普通中英文关键词') }

  return runReadSearch({ keyword: word, limit: 5 }, {
    platform: page.site,
    assertCurrent: page.assertCurrent,
    search: async ({ keyword }) => {
      const { result: before } = await observe(page, false)

      if (before.safe !== true) { throw new SearchInterrupted('页面状态不明，已停止') }
      await navigateSearch(page, rule, keyword)

      return verifyResult(page, rule, keyword)
    }
  })
}
