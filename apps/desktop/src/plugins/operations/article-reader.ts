import { type BylineReader, bylineSource, type OwnByline, ownBylineSource } from './article-byline'
import type { OpenOptions } from './article-navigation'
import { articleKey, articleRoutes, routeOfArticle } from './article-route'
import { boundedRead } from './browser-timeouts'
import { type DraftObservation, draftPrincipal } from './draft-observation'
import { waitForPage } from './lesson-loading'
import { markedPlacement } from './lesson-placement'
import { type PublicContext, publicContextSource, sensitiveLessonText } from './lesson-privacy'
import { type LessonPage, SearchInterrupted, type SearchPhase } from './search-lesson-reader'
import type { SearchTiming } from './search-schedule'

export type ArticleMode = 'teach' | 'trial' | 'read'

const layoutProtocols = {
  article: 1, main: 1, 'article-body': 2,
  'article-header': 3, 'article-title-body': 3,
  'main-header': 3, 'main-title-body': 3, 'main-header-body': 3
}

export type Layout = keyof typeof layoutProtocols

export function articleLayout(layout: unknown): layout is Layout {
  return typeof layout === 'string' && Object.hasOwn(layoutProtocols, layout)
}

export interface ArticleRule {
  route: string
  layout: Layout
}

export interface ArticleVersion {
  version: number
  rule: ArticleRule
  passes: number
  blocked: boolean
  restored_from?: number
  verified_at?: string
}

export interface ArticleLesson {
  protocol: number
  supports_history?: boolean
  supports_open?: boolean
  supports_save_receipt?: boolean
  supports_layout_recheck?: boolean
  restored_from?: number
  verified_at?: string
  wait_for_body?: boolean
  layouts?: Layout[]
  version?: number
  rule?: ArticleRule
  previous?: ArticleRule
  blocked?: boolean
  passes?: number
}

export interface SearchResults {
  exactPath?: string
  search: string
  ids: string[]
  options?: OpenOptions
}

export interface ArticleResponse {
  timing?: SearchTiming
  article_choices?: { index: number; saved?: boolean; shares?: number; added?: boolean; listed_at?: string }[]
  reading?: string
  listed_at?: string
  cleared?: boolean
  opening?: 'check_link' | 'open_link' | 'landed'
  article_history?: ArticleVersion[]
  phase?: SearchPhase
  byline_available?: boolean
  draft_available?: boolean
  draft_principal?: string
  draft_check?: DraftObservation
  challenge?: string
  trial_available?: boolean
  web_check?: TrialWebCheck
  revision: number
  article?: ArticleLesson
  session?: string
  expires?: number
  mode?: ArticleMode
  attempt?: string
  candidate?: string
  preview?: string
  source_id?: string
  saved_digest?: string
}

export interface TrialWebCheck {
  state: 'same' | 'different'
  observed_at: string
  disputes?: ('text' | 'author' | 'day')[]
  byline?: { author: 'same' | 'different' | 'unknown'; day: 'same' | 'different' | 'unknown' }
}

export interface Preview {
  path: string
  title: string
  text: string
  preview: string
}

type Comparison = Preview & { draft?: boolean }

export interface Candidate {
  path: string
  layout: Layout
  candidate: string
}

export type ArticleApi = (action: string, fields: Record<string, unknown>) => Promise<ArticleResponse>
const invalid = '请在当前窗口手动打开最近一次搜索中的一篇公开文章'
const stale = '页面或授权已变化，请重新确认'

export function articlePath(page: LessonPage, recent: SearchResults) {
  page.assertCurrent()
  const url = new URL(page.guest.getURL())
  const key = articleKey(articleRoutes, url.pathname)

  if (!key || url.protocol !== 'https:' || url.href !== page.origin + url.pathname ||
    (recent.exactPath && recent.exactPath !== url.pathname) || !recent.ids.includes(key) || page.guest.isLoadingMainFrame?.()) {
    throw new SearchInterrupted(invalid)
  }

  return url.pathname
}

// This function is serialized into the guest. No form values, URLs, markup or raw
// strings leave it on demonstration, trial, structural drift or a sensitive page.
function publicArticle(origin: string, path: string, approved: string, allowed: PublicContext,
  blocks: typeof articleBlocks, visible: typeof visibleBlocks, extract: typeof excerpt, privateText: typeof sensitiveLessonText,
  placed: typeof markedPlacement, byline?: BylineReader, own?: OwnByline) {
  if (!allowed(origin, path) || location.href !== origin + path || document.querySelector(
    'input:not([type="search" i]),video,audio,embed,object'
  )) { return null }

  const roots = document.querySelectorAll('main,[role="main"]')

  if (roots.length !== 1 || roots[0].closest('[aria-busy="true" i]') ||
      roots[0].querySelector('form,button,input,[role="textbox"],[aria-busy="true" i]')) { return null }

  const match = blocks(roots[0], approved)

  if (!match) { return { layout: 'changed' } }

  if (placed(match.root) || !visible(match.nodes)) { return null }

  if (!approved) { return { layout: match.layout } }

  // A directly opened page is outside the search results. Only the author's
  // own dated article can be compared, and no excerpt may leave the guest.
  if (own && (!byline || !own(match.root, visible, privateText))) {return null}
  const words = extract(match.nodes, match.layout, privateText)

  return words && byline ? byline(match.root, words, own ? '' : path, visible, privateText) : words
}

function articleBlocks(main: Element, approved: string): { root: Element; layout: Layout; nodes: HTMLElement[] } | null {
  const articles = main.querySelectorAll('article')

  if (articles.length > 1) { return null }
  const root = articles[0] ?? main
  const body = root.querySelector(':scope > :is(div,section)[itemprop~="articleBody"]')
  const header = root.querySelector(':scope > header:has(> h1)')

  // Pin all three positions. Moving just the title must not widen an old grant.
  const shapes: Layout[] = articles.length
    ? ['article', 'article-title-body', 'article-header', 'article-body']
    : ['main', 'main-title-body', 'main-header', 'main-header-body']

  const layout = shapes[(header ? 2 : 0) + (body ? 1 : 0)]

  if (approved && approved !== layout) { return null }

  if (header || body) {
    if (main.querySelectorAll('[itemprop~="articleBody"]').length !== Number(Boolean(body)) ||
        root.querySelectorAll('header').length !== Number(Boolean(header))) { return null }
  }

  const titles = (header ?? root).querySelectorAll(':scope > h1')
  const paragraphs = (body ?? root).querySelectorAll(':scope > p')

  if (titles.length !== 1 || root.querySelectorAll('h1').length !== 1 ||
    !paragraphs.length || paragraphs.length > 30 || root.querySelectorAll('p').length !== paragraphs.length) {
    return null
  }

  return { root, layout, nodes: [titles[0], ...paragraphs] as HTMLElement[] }
}

function visibleBlocks(nodes: HTMLElement[]) {
  for (const node of nodes) {
    if (node.children.length || !node.getClientRects().length || node.closest('[hidden],[inert],[aria-hidden="true"]')) { return false }

    for (let ancestor: HTMLElement | null = node; ancestor; ancestor = ancestor.parentElement) {
      const style = getComputedStyle(ancestor)

      if (style.visibility !== 'visible' || style.opacity === '0' || style.display === 'none') { return false }
    }
  }

  return true
}

function excerpt(nodes: HTMLElement[], layout: Layout, privateText: typeof sensitiveLessonText) {
  const [title, ...lines] = nodes.map(node => node.innerText.trim())
  const text = lines.join('\n').trim()

  if (!title || title.length > 160 || title.includes('\n') || text.length < 20 || text.length > 6000 ||
    privateText(title + '\n' + text)) { return null }

  return { layout, title, text }
}

async function fingerprint(path: string, title: string, text: string) {
  const content = new TextEncoder().encode(JSON.stringify([path, title, text]))
  const hash = await crypto.subtle.digest('SHA-256', content)

  return Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2, '0')).join('')
}

export function supportedArticle(article?: ArticleLesson): article is ArticleLesson {
  if (!article?.rule) {return article?.protocol === 1}
  const layout = article.rule.layout

  return Object.hasOwn(layoutProtocols, layout) && article.protocol === layoutProtocols[layout]
}

function checkPermit(permit: ArticleResponse, mode: ArticleMode, current: ArticleResponse, started: number) {
  if (!permit.attempt || permit.mode !== mode || permit.revision !== current.revision || !permit.session ||
      permit.session !== current.session || !supportedArticle(permit.article) || permit.article.blocked && mode !== 'teach' ||
      !Number.isFinite(permit.expires) || permit.expires! * 1000 <= Date.now() || performance.now() - started >= 5000) {
    throw new SearchInterrupted(stale)
  }
}

function approvedLayout(mode: ArticleMode, path: string, current: ArticleResponse, permit: ArticleResponse) {
  if (mode === 'teach') { return '' }
  const rule = current.article?.rule

  if (!rule || rule.route !== routeOfArticle(path) || permit.article?.rule?.route !== rule.route ||
    permit.article.rule.layout !== rule.layout) { throw new SearchInterrupted(stale) }

  if (mode === 'trial') { return '' }

  if (current.article?.passes !== 2 || permit.article.passes !== 2 || !rule.layout) { throw new SearchInterrupted(stale) }

  return rule.layout
}

function validateSample(mode: ArticleMode, layout: string, value: { title?: unknown; text?: unknown }) {
  if (mode !== 'read' || layout === 'changed') {return}

  if (typeof value.title !== 'string' || !value.title || value.title.length > 160 ||
      typeof value.text !== 'string' || value.text.length < 20 || value.text.length > 6000) {
    throw new SearchInterrupted('正文格式不符，未生成预览')
  }

  if (sensitiveLessonText(value.title + '\n' + value.text)) {
    throw new SearchInterrupted('正文可能含敏感信息，未生成预览')
  }
}

async function bylineFields(path: string, preview: Preview, value: Record<string, unknown>) {
  if (value.layout === 'changed') {return {path, author: '', published: '', digest: ''}}
  const { author, published, digest } = value

  if (typeof author !== 'string' || author && !/^[a-f0-9]{64}$/.test(author) ||
      typeof published !== 'string' || published && !/^\d{4}-\d\d-\d\dT[\d:.+-]{5,21}Z?$/.test(published) ||
      digest !== await fingerprint(path, preview.title, preview.text)) {
    throw new SearchInterrupted('正文或页面信息已变化，请重新预览')
  }

  return { path, author, published, digest }
}

async function waitForArticle(page: LessonPage, path: string, valid: () => number) {
  const origin = JSON.stringify(page.origin)
  const allowed = `(${publicContextSource()})(${origin},${JSON.stringify(path)}) && location.href === ${JSON.stringify(page.origin + path)}`

  const loading = await waitForPage(page.guest, 'article', valid,
    changing => `(${allowed}) ? Promise.resolve(${changing}).then(busy => (${allowed}) ? busy : null) : null`,
    () => new SearchInterrupted('未找到安全的公开正文，页面仍在加载，请稍后再试', 'failed'))

  if (loading !== false) { throw new SearchInterrupted('未找到安全的公开正文，页面可能包含敏感信息') }
}

async function authorizeSample(page: LessonPage, path: string, ready: ArticleResponse,
  valid: () => number, observe: () => Promise<ArticleResponse>) {
  if (ready.phase !== 'ready') { throw new SearchInterrupted(stale) }
  await waitForArticle(page, path, valid)
  valid()
  const permit = await observe()

  if (permit.phase !== 'observe' || permit.attempt !== ready.attempt || permit.expires! > ready.expires!) {
    throw new SearchInterrupted(stale)
  }

  return permit
}

function articleSource(origin: string, path: string, approved: string, challenge?: string, author?: string) {
  const args = [JSON.stringify(origin), JSON.stringify(path), JSON.stringify(approved), publicContextSource(),
    articleBlocks.toString(), visibleBlocks.toString(), excerpt.toString(), sensitiveLessonText.toString(), markedPlacement.toString()]

  if (challenge) { args.push(bylineSource(challenge, fingerprint)) }

  if (author) {args.push(ownBylineSource(author))}

  return '(' + publicArticle.toString() + ')(' + args.join(',') + ')'
}

export function comparisonSource(url: URL, grant?: { layout: Layout; challenge: string; actor: string }) {
  if (!grant) {return articleSource(url.origin, url.pathname, '')}

  if (!grant.actor || !/^[a-f0-9]{32}$/.test(grant.challenge) || !articleLayout(grant.layout)) {
    throw new SearchInterrupted(stale)
  }

  return articleSource(url.origin, url.pathname, grant.layout, grant.challenge, grant.actor)
}

async function sampleArticle(page: LessonPage, path: string, approved: string, challenge?: string) {
  return page.guest.executeJavaScript(articleSource(page.origin, path, approved, challenge)).catch(() => null)
}

function reportedLayout(value: { layout: string } | null, mode: ArticleMode, permit: ArticleResponse): Layout | 'changed' {
  if (!value || (value.layout !== 'changed' && !articleLayout(value.layout))) {
    throw new SearchInterrupted('未找到安全的公开正文，页面可能包含敏感信息或不支持的内容')
  }

  if (value.layout === 'changed') { return 'changed' }
  const layout = value.layout

  if (mode === 'teach' && layoutProtocols[layout] > 1 && !permit.article?.layouts?.includes(layout)) {
    throw new SearchInterrupted('当前后台不支持分区正文的这种版式，请更新后再示范')
  }

  // Earlier backends understand drift, but cannot accept newer layout names.
  return mode === 'trial' && layout !== permit.article?.rule?.layout ? 'changed' : layout
}

function validResult(result: ArticleResponse, current: ArticleResponse, byline?: Comparison) {
  if (result.session !== current.session || !supportedArticle(result.article)) { throw new SearchInterrupted(stale) }

  if (byline && !result.article.blocked && !(byline.draft ? result.draft_check : result.web_check?.byline)) {
    throw new SearchInterrupted(stale)
  }

  return result.article
}

export async function saveArticle(current: ArticleResponse, recent: SearchResults, item: Preview, api: ArticleApi, check: () => void) {
  const binding = { revision: current.revision, search: recent.search }
  const uncertain = '入库结果未确认，请到当前主题的资料库核对。不会自动重复保存。'
  let saved: ArticleResponse | undefined
  let reason = ''

  check()

  try {
    saved = await api('article_save', { ...binding, ...item })
  } catch (error) {
    if (error instanceof Error) {reason = error.message}
  }

  check()

  const canCheck = current.article?.supports_save_receipt === true

  if (typeof saved?.source_id === 'string' && saved.source_id && (!canCheck || /^[a-f0-9]{64}$/.test(saved.source_id))) {
    validResult(saved, current)

    if (saved.revision !== current.revision) {throw new SearchInterrupted(stale)}

    return { result: saved, recovered: false }
  }

  const message = reason ? `${reason} ${uncertain}` : uncertain

  if (!canCheck) {throw new Error(message)}

  // The server may already have committed. Only ask about the original preview.
  const digest = await fingerprint(item.path, item.title, item.text)
  check()
  const result = await api('article_receipt', { ...binding, preview: item.preview, digest }).catch(() => undefined)
  check()

  if (!result || result.revision !== current.revision || result.saved_digest !== digest ||
      !/^[a-f0-9]{64}$/.test(result.source_id ?? '')) {
    throw new Error(message)
  }

  validResult(result, current)

  return { result, recovered: true }
}

async function startComparison(page: LessonPage, begin: Record<string, unknown>, api: ArticleApi, item: Comparison, check: () => void) {
  if (!item.draft) {return api('article_byline_begin', {...begin, preview: item.preview})}

  if (begin.guard_version !== 1) {throw new SearchInterrupted(stale)}
  const principal = await boundedRead(() => draftPrincipal(page), 5000, () => new SearchInterrupted(stale))
  const words = await fingerprint('', item.title, item.text)
  check()

  return api('article_draft_begin',{...begin, preview: item.preview, principal, words})
}

async function finishComparison(page: LessonPage, fields: Record<string, unknown>, api: ArticleApi, item: Comparison, valid: () => number) {
  if (!item.draft) {return api('article_byline_finish', fields)}
  const principal = await boundedRead(() => draftPrincipal(page), valid() - Date.now(), () => new SearchInterrupted(stale))
  const words = await fingerprint('', item.title, item.text)
  valid()

  return api('article_draft_finish', { ...fields, principal, words })
}

async function sampleAuthorized(page: LessonPage, path: string, approved: string, permit: ArticleResponse,
  valid: () => number, byline?: Comparison) {
  if (byline && !/^[a-f0-9]{32}$/.test(permit.challenge ?? '')) {throw new SearchInterrupted(stale)}

  if (byline?.draft) {
    const principal = await boundedRead(() => draftPrincipal(page), valid() - Date.now(), () => new SearchInterrupted(stale))

    if (principal !== permit.draft_principal) {throw new SearchInterrupted('网页账号已改变，未读取作品署名和时间')}
  }

  return boundedRead(() => sampleArticle(page, path, approved, byline ? permit.challenge : undefined),
    valid() - Date.now(), () => new SearchInterrupted(stale))
}

export async function inspectArticle(page: LessonPage, recent: SearchResults, mode: ArticleMode,
  current: ArticleResponse, api: ArticleApi, byline?: Comparison) {
  const path = articlePath(page, recent)

  if (byline && (byline.path !== path || mode !== 'read')) {throw new SearchInterrupted(stale)}
  const binding = { search: recent.search, revision: current.revision }
  const started = performance.now()
  let changed = false

  const invalidate = () => { changed = true }
  const events = ['did-start-navigation', 'did-navigate-in-page']

  const check = () => {
    if (changed || page.signal?.aborted || articlePath(page, recent) !== path) { throw new SearchInterrupted(stale) }
  }

  let active: string | undefined

  const cancel = () => {
    if (!active) {return}

    const attempt = active
    active = undefined
    void api('cancel', { revision: current.revision, attempt }).catch(() => { /* Lease expires independently. */ })
  }

  for (const event of events) { page.guest.addEventListener(event, invalidate) }
  page.signal?.addEventListener('abort', cancel, { once: true })

  try {
    const guarded = current.article?.wait_for_body === true
    const begin = guarded ? { ...binding, path, guard_version: 1 } : { ...binding, path }

    let permit = byline
      ? await startComparison(page, begin, api, byline, check)
      : await api('article_begin', { ...begin, mode })

    active = permit.attempt

    const valid = () => {
      check()
      checkPermit(permit, mode, current, started)

      return permit.expires! * 1000
    }

    valid()

    if (guarded) {
      permit = await authorizeSample(page, path, permit, valid,
        () => api('article_observe', { ...binding, path, attempt: active }))
      valid()
    }

    const approved = approvedLayout(mode, path, current, permit)

    const value = await sampleAuthorized(page, path, approved, permit, valid, byline)
    valid()

    const layout = reportedLayout(value, mode, permit)

    if (byline) {
      const fields = await bylineFields(path, byline, value)
      valid()
      const result = await finishComparison(page, { ...binding, attempt: active, layout, ...fields }, api, byline, valid)
      active = undefined
      check()

      validResult(result, current, byline)

      return { result }
    }

    validateSample(mode, layout, value)
    const reading = mode === 'read' && layout === approved
    const digest = reading ? await fingerprint(path, value.title, value.text) : ''
    valid()
    const result = await api('article_finish', { ...binding, attempt: active, layout, digest })
    active = undefined
    check()

    const article = validResult(result, current)

    const candidate: Candidate | undefined = mode === 'teach' && result.candidate
      ? { candidate: result.candidate, path, layout: value.layout } : undefined

    const preview: Preview | undefined = reading && result.preview && !article.blocked
      ? { preview: result.preview, path, title: value.title, text: value.text } : undefined

    return { result, candidate, preview }
  } finally {
    for (const event of events) { page.guest.removeEventListener(event, invalidate) }

    page.signal?.removeEventListener('abort', cancel)
    cancel()
  }
}
