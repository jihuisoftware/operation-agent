import { articleKey, articleRoutes } from './article-route'
import { loadingResults, waitForPage } from './lesson-loading'
import { markedPlacement } from './lesson-placement'
import { type PublicContext, publicContextSource, sensitiveLessonText } from './lesson-privacy'
import { runReadSearch } from './read-search'
import { formConfirmationSource, formTarget, searchDestination, searchHome, searchRoute } from './search-form'
import { resultRegionSource } from './search-result-region'
import type { Guest } from './types'

export interface SearchEntry {
  path: string
  parameter: string
}

export interface SearchRule extends SearchEntry {
  layout: keyof typeof resultLayouts
}

export interface LinkSnapshot {
  url: string
  rule: SearchRule
  links: ('plain' | 'slash' | '')[]
}

export const resultLayouts = {
  article: '文章卡片', list: '列表',
  'region-article': '「搜索结果」区的文章卡片', 'region-list': '「搜索结果」区的列表',
  'heading-article': '「搜索结果」标题下的文章卡片', 'heading-list': '「搜索结果」标题下的列表',
  'articles-article': '「文章」中的文章卡片', 'articles-list': '「文章」中的列表',
  'posts-article': '「帖子」中的文章卡片', 'posts-list': '「帖子」中的列表',
  'notes-article': '「笔记」中的文章卡片', 'notes-list': '「笔记」中的列表'
}

export interface LessonPage {
  guest: Guest
  origin: string
  site: string
  assertCurrent: () => void
  signal?: AbortSignal
}

export type SearchPhase = 'navigate' | 'ready' | 'observe'
export interface AuthorizedPage extends LessonPage {
  waitForResults?: boolean
  authorize: (phase: SearchPhase) => Promise<number>
}

export interface SearchPermit {
  revision: number
  version?: number
  repair_version?: number
  session?: string
  attempt?: string
  guard_version?: number
  wait_for_results?: boolean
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

export class SearchSections extends Error {
  readonly expires = performance.now() + 60000
  constructor(readonly entry: SearchEntry, readonly choices: SearchRule['layout'][]) {
    super('请在当前结果页选择要学习的分类')
  }
}

export interface SectionSelection {
  offer: SearchSections
  layout: SearchRule['layout']
}

function matchesRepair(receipt: SearchPermit, repair?: number) {
  if (repair === undefined) { return receipt.repair_version === undefined && !receipt.blocked }

  return Number.isSafeInteger(repair) && repair > 0 && receipt.version === repair &&
    receipt.repair_version === repair && !!receipt.blocked && Object.hasOwn(driftLabels, receipt.blocked)
}

export function authorizedPage(reader: LessonPage, permit: SearchPermit,
  api: (action: 'gate', fields: Record<string, unknown>) => Promise<SearchPermit>, repair?: number): AuthorizedPage {
  const { attempt, revision, session } = permit

  if (permit.guard_version !== 1 || !attempt || !session || !/^[a-f0-9]{64}$/.test(session)) {
    throw new SearchInterrupted('请更新运营后端再开始搜索')
  }

  if (permit.paused || !matchesRepair(permit, repair)) {
    throw new SearchInterrupted('本次许可已失效，请重新确认搜索')
  }

  return { ...reader, waitForResults: permit.wait_for_results === true, authorize: async phase => {
    const started = performance.now()
    const result = await api('gate', { revision, attempt, phase })
    reader.assertCurrent()

    if (result.attempt !== attempt || result.phase !== phase || result.revision !== revision || result.session !== session ||
      result.paused || result.blocked !== permit.blocked || !matchesRepair(result, repair) ||
      typeof result.expires !== 'number' || !Number.isFinite(result.expires) ||
      result.expires * 1000 <= Date.now() || performance.now() - started >= 5000) {
      throw new SearchInterrupted('本次许可已失效，请重新确认搜索')
    }

    return result.expires * 1000
  } }
}

export function validKeyword(value: string) {
  const word = value.trim().normalize('NFC')

  return /^[a-zA-Z0-9À-ÖØ-öø-ſ一-鿿ぁ-ゖァ-ヺー가-힣 ]{1,40}$/u.test(word) && !sensitiveLessonText(word, 'keyword')
}

export function validateRule(rule: SearchRule) {
  if (!rule || !searchDestination(rule.path, rule.parameter) ||
    (searchRoute(rule.path) === 'root' && ['article', 'list'].includes(rule.layout)) ||
    !Object.keys(resultLayouts).includes(rule.layout) || Object.keys(rule).length !== 3) {
    throw new Error('搜索规则无效，请停用后重新示范')
  }
}

export function locationOf(page: LessonPage, home = false) {
  page.assertCurrent()
  const url = new URL(page.guest.getURL())

  if (url.protocol !== 'https:' || url.origin !== page.origin || url.username || url.password || url.hash) {
    throw new UnexpectedPage('页面已离开授权站点或含有敏感参数，请返回原平台')
  }

  if (home && searchHome(url.pathname) && !url.search) { return url }
  const entries = [...url.searchParams]

  if (entries.length !== 1 || !searchDestination(url.pathname, entries[0][0]) || !validKeyword(entries[0][1])) {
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

function visibleLink(link: Element, origin: string, identify: (path: string) => string | undefined) {
  const raw = link.getAttribute('href')!
  const target = new URL(raw, location.href)

  if (target.origin !== origin || target.search || target.hash || target.username || target.password) { return }

  const key = identify(target.pathname)

  if (!key) { return }

  // A search observation can include more links than an automatic navigation.
  // Never reconstruct one from a relative URL, a rewritten path or a control.
  const direct = (raw === target.pathname || raw === target.href) && target.href === origin + target.pathname &&
    !link.closest('form,button,[role="button"],[download],[ping],[onclick],[contenteditable],[aria-disabled="true"]') &&
    !document.querySelector('base[href]') && link.namespaceURI === 'http://www.w3.org/1999/xhtml'

  return { key, shape: direct ? (target.pathname.endsWith('/') ? 'slash' : 'plain') : '' }
}

function formRisk(resolve: typeof formTarget, expectedOrigin: string, path: string, route: string) {
  // Only inspect method and destination metadata. Never click a control or read field values.
  if (route) {
    const matches = (action: string | null) => resolve(expectedOrigin, path, action) === route

    const forms = document.querySelectorAll('form')

    if (forms.length > 8) { return 'blocked' }

    for (const form of forms) {
      const target = form.getAttribute('action')
      const post = form.matches('[method="post" i]')

      if (post && matches(target)) { return 'method' }

      const overrides = form.querySelectorAll('[formaction],[formmethod]')

      if (overrides.length > 8) { return 'blocked' }

      for (const button of overrides) {
        if ((post || button.matches('[formmethod="post" i]')) &&
          matches(button.getAttribute('formaction') ?? target)) { return 'method' }
      }
    }
  }

  return document.querySelector('form[method="post" i],[formmethod="post" i]') ? 'blocked' : 'safe'
}

function resultGroup(placed: typeof markedPlacement, root: Element) {
  const articles = root.querySelectorAll(':scope article a[href]')
  const items = root.querySelectorAll(':scope li a[href],:scope [role="listitem"] a[href]')
  const empty = root.querySelectorAll('[role="status"][data-search-empty]')

  if ([articles, items, empty].filter(group => group.length).length !== 1) { return null }
  const excluded = 'aside,nav,[role="navigation"],[role="complementary"]'

  if (empty.length) {
    return empty.length === 1 && !empty[0].closest(excluded) && !placed(empty[0]) ? { layout: 'empty', links: empty } : null
  }

  // Distinguish sibling lists even when their links share the same post route.
  const links = articles.length ? articles : items

  if (links.length > 256) { return null }
  const selector = articles.length ? 'article' : 'li,[role="listitem"]'
  const owner = links[0].closest(selector)?.parentElement

  for (const link of links) {
    if (link.closest(selector)?.parentElement !== owner || link.closest(excluded)) { return null }
  }

  const placements = new Map<Element, boolean>()

  const eligible = Array.from(links).slice(0, 50).filter(link => {
    const card = link.closest(selector)!

    if (!placements.has(card)) { placements.set(card, placed(card)) }

    return !placements.get(card)
  })

  return { layout: articles.length ? 'article' : 'list', links: eligible }
}

function readLinks(links: Iterable<Element>, visible: typeof visibleResult, publicLink: typeof visibleLink,
  origin: string, identify: (path: string) => string | undefined, capture: boolean) {
  const found = new Map<string, string>()

  for (const link of links) {
    if (!visible(link)) { continue }
    const item = publicLink(link, origin, identify)

    if (!item || (found.size === 5 && !found.has(item.key))) { continue }

    const prior = found.get(item.key)
    found.set(item.key, prior === undefined || prior === item.shape ? item.shape : '')

    if (!capture && found.size === 5) { break }
  }

  return { ids: [...found.keys()], ...(capture ? { links: [...found.values()] } : {}) }
}

interface ResultScope {
  prefix: string
  root: Element
  sectionsByName: Map<string, Element>
}

// Only return canonical choices to the host. Never read an address from
// another category, even while the user is choosing what to teach.
function chooseGroup(scope: ResultScope, group: (root: Element) => ReturnType<typeof resultGroup>,
  expected: string, offered: string[]) {
  const prefix = expected.slice(0, expected.lastIndexOf('-') + 1)

  if (!scope.sectionsByName.size) {
    if (expected && prefix !== scope.prefix) { return { changed: true } }

    return { prefix: scope.prefix, match: group(scope.root) }
  }

  const choices: string[] = []
  let match: ReturnType<typeof resultGroup> = null

  for (const [name, root] of scope.sectionsByName) {
    const candidate = group(root)

    if (!candidate) { return { ambiguous: true } }

    if (candidate.layout !== 'empty' && candidate.links.length) { choices.push(name + '-' + candidate.layout) }

    if (prefix === name + '-') { match = candidate }
  }

  choices.sort()

  if (!expected) { return choices.length ? { choices } : { ambiguous: true } }

  if (!match || (offered.length && choices.join() !== offered.join())) { return { changed: true } }

  return { prefix, match }
}

const riskSource = `(${formRisk.toString()}).bind(null,${formTarget.toString()})`

function publicResults(expectedOrigin: string, path: string, inspect: boolean, publicLink: typeof visibleLink,
  allowed: PublicContext, route: string, classify: (origin: string, path: string, route: string) => string, visible: typeof visibleResult,
  identify: (path: string) => string | undefined,
  locate: (main: Element, visible: typeof visibleResult) => ResultScope | null,
  group: (root: Element) => ReturnType<typeof resultGroup>,
  read: typeof readLinks, expected: string, loading: typeof loadingResults, choose: typeof chooseGroup, offered: string[],
  confirm: ((origin: string, path: string) => boolean) | null, capture: boolean) {
  if (!allowed(expectedOrigin, path, false)) { return null }
  const risk = classify(expectedOrigin, path, route)

  if (risk !== 'safe') { return risk === 'method' ? { unsafe: true } : null }

  if (inspect && loading()) { return { loading: true } }

  if (confirm && !confirm(expectedOrigin, path)) { return { missingEntry: true } }

  const roots = document.querySelectorAll('main,[role="main"]')

  if (roots.length > 1) { return { ambiguous: true } }

  if (!inspect) { return { safe: true } }

  if (!roots.length) { return { ambiguous: true } }
  const scope = locate(roots[0], visible)

  if (!scope) { return { ambiguous: true } }
  const selection = choose(scope, group, expected, offered)

  if (!('match' in selection)) { return selection }
  const { match, prefix } = selection

  if (!match) { return { ambiguous: true } }
  const { links } = match

  if (match.layout === 'empty') {
    return visible(links[0]) ? { layout: 'empty', ids: [] } : { ambiguous: true }
  }

  const layout = prefix + match.layout

  if (expected && expected !== layout) { return { changed: true } }
  const sample = read(links, visible, publicLink, expectedOrigin, identify, capture)

  return sample.ids.length ? { layout, ...sample } : { ambiguous: true }
}

async function observe(page: LessonPage, inspect: boolean, entry: SearchEntry, expected = '', offered: string[] = [], capture = false) {
  const url = locationOf(page, !inspect)

  const args = [JSON.stringify(page.origin), JSON.stringify(url.pathname), inspect, visibleLink.toString(),
    publicContextSource(), JSON.stringify(entry.path), riskSource, visibleResult.toString(),
    `(${articleKey.toString()}).bind(null,${JSON.stringify(articleRoutes)})`,
    resultRegionSource(searchRoute(entry.path) === 'root'), `(${resultGroup.toString()}).bind(null,${markedPlacement.toString()})`,
    readLinks.toString(), JSON.stringify(expected), loadingResults.toString(), chooseGroup.toString(), JSON.stringify(offered),
    formConfirmationSource(entry), capture]

  const result = await page.guest.executeJavaScript(`(${publicResults.toString()})(${args.join(',')})`).catch(() => {
    throw new SearchInterrupted('当前页面无法读取，请返回公开搜索页再试', 'failed')
  })

  if (!result || locationOf(page, !inspect).href !== url.href) {
    throw new SearchInterrupted('页面发生变化、存在敏感操作或找不到唯一的公开结果列表，已停止')
  }

  if (result.loading) { throw new SearchInterrupted('搜索结果仍在加载，请稍后再试', 'failed') }

  if (result.unsafe) { throw new SearchDrift('method') }

  if (result.missingEntry) {
    if (inspect && expected && !offered.length) { throw new SearchDrift('target') }
    const source = searchRoute(entry.path) === 'root' ? '首页' : '栏目'
    throw new SearchInterrupted(`请返回对应${source}，让原搜索框出现在画面中，再核对搜索入口`)
  }

  if (result.changed) { throw new SearchDrift('layout') }

  if (result.ambiguous) { throw new SearchDrift('ambiguous') }

  return { url, result }
}

function resultIds(result: unknown) {
  const sample = result as { layout?: unknown; ids?: unknown }

  if (!Array.isArray(sample.ids) || sample.ids.length > 5 ||
    sample.ids.some(id => typeof id !== 'string' || !/^[a-zA-Z0-9_-]{1,120}$/.test(id)) ||
    (sample.layout === 'empty') !== (sample.ids.length === 0)) { throw new SearchInterrupted('搜索结果格式异常', 'failed') }

  return sample.ids as string[]
}

function sectionOffer(entry: SearchEntry, choices: unknown) {
  if (!Array.isArray(choices) || !choices.length || choices.length > 3 ||
    choices.some(value => typeof value !== 'string' || !/^(articles|posts|notes)-(article|list)$/.test(value)) ||
    new Set(choices.map(value => value.split('-')[0])).size !== choices.length) {
    throw new SearchInterrupted('分类格式异常，请重新识别', 'failed')
  }

  return new SearchSections(entry, choices)
}

// Only the rule and count are sent with a suggestion. The temporary check
// stays with this exact in-memory rule, never a saved or deserialized one.
const demonstrations = new WeakMap<SearchRule | SearchSections, { guest: Guest; address: string; digest?: string }>()

async function sampleDigest(value: string | string[]) {
  const input = new TextEncoder().encode(JSON.stringify(value))
  const bytes = await crypto.subtle.digest('SHA-256', input)

  return Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, '0')).join('')
}

async function requireSamePage(page: LessonPage, url: URL, sample: SearchRule | SearchSections) {
  const prior = demonstrations.get(sample)

  if (prior?.guest !== page.guest || prior.address !== await sampleDigest(url.href) || locationOf(page).href !== url.href) {
    throw new SearchInterrupted('搜索词或页面已变化，请重新识别当前页')
  }

  return prior
}

export async function demonstrateSearch(page: LessonPage, selection?: SectionSelection) {
  const current = locationOf(page)
  const entry = { path: current.pathname, parameter: [...current.searchParams.keys()][0] }
  const offer = selection?.offer

  if (selection && (!offer || performance.now() >= offer.expires || offer.entry.path !== entry.path ||
    offer.entry.parameter !== entry.parameter || !offer.choices.includes(selection.layout))) {
    throw new SearchInterrupted('分类选择已失效，请重新识别当前页')
  }

  if (offer) {await requireSamePage(page, current, offer)}
  const { result } = await observe(page, true, entry, selection?.layout, offer?.choices)

  if (!selection && result.choices) {
    const options = sectionOffer(entry, result.choices)
    demonstrations.set(options, { guest: page.guest, address: await sampleDigest(current.href) })

    if (locationOf(page).href !== current.href) {throw new SearchDrift('target')}
    throw options
  }

  if (!selection && /^(articles|posts|notes)-/.test(result.layout)) {
    throw new SearchInterrupted('请先选择分类')
  }

  if (selection && (selection.layout !== result.layout || performance.now() >= selection.offer.expires)) {
    throw new SearchDrift('layout')
  }

  if (result.layout === 'empty') { throw new Error('没有可用于学习的结果，请换一个公开关键词后再试') }
  const rule: SearchRule = { ...entry, layout: result.layout }
  validateRule(rule)

  const ids = resultIds(result)
  const [address, digest] = await Promise.all([sampleDigest(current.href), sampleDigest([rule.layout, ...ids])])

  if (locationOf(page).href !== current.href) {throw new SearchDrift('target')}
  demonstrations.set(rule, { guest: page.guest, address, digest })

  return { rule, count: ids.length }
}

function resultTarget(page: LessonPage, rule: SearchEntry, keyword: string) {
  try {
    const url = locationOf(page)

    if (url.pathname !== rule.path || url.searchParams.get(rule.parameter) !== keyword) {
      throw new SearchDrift('target')
    }

    return url
  } catch (error) {
    if (error instanceof UnexpectedPage) { throw new SearchDrift('target') }
    throw error
  }
}

async function verifyResult(page: LessonPage, rule: SearchRule, keyword: string, capture?: (snapshot: LinkSnapshot) => void) {
  resultTarget(page, rule, keyword)
  const { result, url } = await observe(page, true, rule, rule.layout, [], Boolean(capture))

  if (result.layout !== rule.layout && result.layout !== 'empty') { throw new SearchDrift('layout') }

  const ids = resultIds(result)

  if (capture && ids.length && Array.isArray(result.links) && result.links.length === ids.length &&
    result.links.every((value: unknown) => value === '' || value === 'plain' || value === 'slash')) {
    capture({ url: url.href, rule, links: [...result.links] })
  }

  return ids
}

export async function verifyResultLinks(page: LessonPage, snapshot: LinkSnapshot, ids: string[]) {
  const url = locationOf(page)
  const keyword = url.searchParams.get(snapshot.rule.parameter)

  if (url.href !== snapshot.url || !keyword) { throw new SearchInterrupted('请回到原搜索结果重新确认') }
  let same = false

  const current = await verifyResult(page, snapshot.rule, keyword, next => {
    same = next.url === snapshot.url && next.links.every((value, i) => snapshot.links[i] === value)
  })

  if (!same || current.length !== ids.length || current.some((id, i) => id !== ids[i])) {
    throw new SearchInterrupted('结果列表已变化，请重新搜索')
  }
}

export async function checkReadingOrigin(page: LessonPage, rule: SearchRule) {
  validateRule(rule)
  const current = locationOf(page)

  if (current.pathname !== rule.path || !current.searchParams.has(rule.parameter)) {
    throw new SearchInterrupted('请返回本组搜索结果页后再核对待读链接')
  }

  const { result } = await observe(page, false, rule)

  if (result.safe !== true) {throw new SearchInterrupted('页面状态不明确，已停止')}
}

export async function recheckSearchSample(page: LessonPage, rule: SearchRule, offer?: SearchSections) {
  const url = locationOf(page)
  const keyword = url.searchParams.get(rule.parameter)

  if (!keyword || url.pathname !== rule.path) { throw new SearchDrift('target') }
  const original = await requireSamePage(page, url, rule)

  let digest: string | undefined
  let count: number

  if (offer) {
    const sample = await demonstrateSearch(page, { offer, layout: rule.layout })
    digest = demonstrations.get(sample.rule)?.digest
    count = sample.count
  } else {
    const ids = await verifyResult(page, rule, keyword)
    digest = await sampleDigest([rule.layout, ...ids])
    count = ids.length
  }

  if (!digest || locationOf(page).href !== url.href || digest !== original.digest) {
    throw new SearchInterrupted('搜索词或结果列表已变化，请重新识别当前页')
  }

  return { rule, count }
}

async function checkPhase<T>(page: AuthorizedPage, phase: SearchPhase, run: (valid: () => number) => Promise<T>) {
  page.assertCurrent()
  const url = page.guest.getURL()
  let changed = false

  const invalidate = () => { changed = true }
  const events = ['did-start-navigation', 'did-navigate-in-page']

  for (const event of events) { page.guest.addEventListener(event, invalidate) }

  const started = performance.now()

  const check = (expires: number) => {
    page.assertCurrent()

    if (changed || page.signal?.aborted || page.guest.getURL() !== url || page.guest.isLoadingMainFrame?.()) {
      throw new SearchInterrupted('核对期间网页已变化，请重新确认')
    }

    if (!Number.isFinite(expires) || Date.now() >= expires || performance.now() - started >= 5000) {
      throw new SearchInterrupted('本次许可已失效，请重新确认搜索')
    }

    return expires
  }

  try {
    const expires = await page.authorize(phase)
    check(expires)

    // Keep navigation listeners and the permit deadline active until the
    // guest returns. A late layout error must not freeze a replacement page.
    try {
      return await run(() => check(expires))
    } finally {
      check(expires)
    }
  } finally {
    for (const event of events) { page.guest.removeEventListener(event, invalidate) }
  }
}

async function waitForResults(page: AuthorizedPage, url: URL, valid: () => number) {
  const allowed = `(${publicContextSource()})(${JSON.stringify(url.origin)},${JSON.stringify(url.pathname)},false)`
  const route = JSON.stringify(url.pathname)
  const risk = `${riskSource}(${JSON.stringify(url.origin)},${route},${route})`

  const loading = await waitForPage(page.guest, 'search', valid,
    changing => `${allowed} ? ((risk) => risk === 'safe' ? ${changing} : risk)(${risk}) : null`,
    () => new SearchInterrupted('搜索结果仍在加载，请稍后再试', 'failed'))

  if (loading === 'method') { throw new SearchDrift('method') }

  if (loading !== false) { throw new SearchInterrupted('搜索页发生变化或存在敏感操作，已停止') }
}

export async function navigateSearch<T>(page: AuthorizedPage, entry: SearchEntry, keyword: string,
  recheck: () => Promise<void>, read: () => Promise<T>) {
  if (!searchDestination(entry.path, entry.parameter) || !validKeyword(keyword)) {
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

  if (page.waitForResults) {
    await checkPhase(page, 'ready', valid => waitForResults(page, resultTarget(page, entry, keyword.trim()), valid))
  }

  return checkPhase(page, 'observe', read)
}

export async function replaySearch(page: AuthorizedPage, rule: SearchRule, word: string, capture?: (snapshot: LinkSnapshot) => void) {
  validateRule(rule)

  if (!validKeyword(word)) { throw new Error('请使用不超过 40 字的公开关键词，仅含中日韩文字、常用拉丁字母、数字或空格') }

  return runReadSearch({ keyword: word, limit: 5 }, {
    platform: page.site,
    assertCurrent: page.assertCurrent,
    search: async ({ keyword }) => {
      const check = async () => {
        const { result: before } = await observe(page, false, rule)

        if (before.safe !== true) { throw new SearchInterrupted('页面状态不明，已停止') }
      }

      await check()

      return navigateSearch(page, rule, keyword, check, () => verifyResult(page, rule, keyword, capture))
    }
  })
}
