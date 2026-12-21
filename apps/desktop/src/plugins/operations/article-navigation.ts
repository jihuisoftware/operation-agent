import type { ArticleApi, ArticleResponse, SearchResults } from './article-reader'
import { articleKey, articleRoutes } from './article-route'
import { boundedRead } from './browser-timeouts'
import { sensitiveLessonText } from './lesson-privacy'
import { checkReadingOrigin, type LessonPage, type LinkSnapshot, SearchInterrupted, type SearchRule, verifyResultLinks } from './search-lesson-reader'

export interface ArticleChoice {
  path: string
  index: number
  shares?: number
  saved?: boolean
  added?: boolean
  listedAt?: string
}

export interface OpenOptions {
  snapshot: LinkSnapshot
  revision: number
  session: string
  items: ArticleChoice[]
}

const stale = '搜索结果、窗口或本次许可已变化，请重新搜索。'
const unsafe = /(?:^|[-_])(?:login|logout|signout|signin|messages?|dm|follow|like|share|edit|create|delete|remove|subscribe|publish|reply|submit|pay|checkout|download|token|reset|verify)(?:$|[-_])/i

export function articleLinksEnabled({ article }: ArticleResponse) {
  return article?.supports_open === true && article.passes === 2 && !article.blocked && Boolean(article.rule)
}

export function choicesFromSearch(result: ArticleResponse, ids: string[], snapshot?: LinkSnapshot): OpenOptions | undefined {
  const article = result.article

  if (!snapshot || !result.session || !article?.rule || !articleLinksEnabled(result) ||
    !Array.isArray(result.article_choices) || result.article_choices.length > ids.length) { return }

  const route = article.rule.route
  const prefix = route.replaceAll('/', '-') + '_'
  const items: ArticleChoice[] = []

  for (const row of result.article_choices) {
    const { index } = row
    const flag = snapshot.links[index]
    const id = ids[index]

    if (!Number.isInteger(index) || !id?.startsWith(prefix) || (flag !== 'plain' && flag !== 'slash')) { return }
    const slug = id.slice(prefix.length)
    const path = '/' + route + '/' + slug + (flag === 'slash' ? '/' : '')

    if (articleKey(articleRoutes, path) !== id || sensitiveLessonText(slug, 'keyword') || unsafe.test(slug)) { return }
    items.push({ path, index, shares: row.shares, saved: row.saved, ...(row.added === true && {added: true}),
      ...(row.listed_at && {listedAt: row.listed_at}) })
  }

  if (items.length && new Set(items.map(item => item.path)).size === items.length) {
    return { snapshot, items, session: result.session, revision: result.revision }
  }
}

function checkReply(result: ArticleResponse, current: ArticleResponse, phase: ArticleResponse['opening'], attempt?: string) {
  if (!current.article?.rule || !result.article?.supports_open || result.opening !== phase || !attempt ||
    result.attempt !== attempt || result.session !== current.session ||
    result.revision !== current.revision || result.article?.blocked || result.article?.passes !== 2 ||
    result.article.version !== current.article.version || result.article.rule?.route !== current.article.rule.route ||
    result.article.rule.layout !== current.article.rule.layout) {
    throw new SearchInterrupted(stale)
  }
}

export async function openArticleResult(page: LessonPage, recent: SearchResults, current: ArticleResponse,
  choice: ArticleChoice, api: ArticleApi) {
  const { options } = recent

  if (!options || !options.items.includes(choice) || options.session !== current.session ||
    options.revision !== current.revision || !articleLinksEnabled(current) ||
    articleKey(articleRoutes, choice.path) !== recent.ids[choice.index]) {
    throw new SearchInterrupted(stale)
  }

  const { snapshot } = options
  const binding = { revision: current.revision, path: choice.path, search: recent.search }

  return navigate(page, current, api, binding, snapshot.url, () => verifyResultLinks(page, snapshot, recent.ids))
}

export async function openListedArticle(page: LessonPage, current: ArticleResponse, api: ArticleApi,
  rule: SearchRule, batch: string, path: string, at: string, url: string, consume: () => void) {
  const key = articleKey(articleRoutes, path)
  const slug = path.split('/').filter(Boolean).at(-1)

  if (!articleLinksEnabled(current) || !slug || !key || sensitiveLessonText(slug, 'keyword') || unsafe.test(slug) ||
      !path.startsWith('/' + current.article?.rule?.route + '/') || current.timing?.booking?.list_group !== batch) {
    throw new SearchInterrupted(stale)
  }

  const result = await navigate(page, current, api, {revision:current.revision, path, batch}, url,
    () => checkReadingOrigin(page, rule), consume)

  if (!result.reading || !/^picked-[a-f0-9]{32}$/.test(result.reading) || result.listed_at !== at) {
    throw new SearchInterrupted(stale)
  }

  return { search: result.reading, ids: [key], exactPath: path }
}

type Binding = { revision: number; path: string } & ({ search: string } | { batch: string })

async function navigate(page: LessonPage, current: ArticleResponse, api: ArticleApi, binding: Binding,
  original: string, recheck: () => Promise<void>, consume?: () => void) {
  const prefix = 'batch' in binding ? 'article_list_' : 'article_'
  const target = page.origin + binding.path
  const started = performance.now()
  let changed = false
  let navigating = false
  let attempt: string | undefined

  const moved = () => { changed = true }
  const events = ['did-start-navigation', 'did-navigate-in-page']

  const check = () => {
    page.assertCurrent()

    if (changed || page.signal?.aborted || page.guest.isLoadingMainFrame?.() || page.guest.getURL() !== original ||
      performance.now() - started >= 5000) { throw new SearchInterrupted(stale) }
  }

  const cancel = () => {
    if (navigating) { page.guest.stop?.() }

    if (!attempt) { return }
    const ticket = attempt
    attempt = undefined
    void api('cancel', { revision: current.revision, attempt: ticket }).catch(() => { /* The lease also expires. */ })
  }

  const verify = async (permit: ArticleResponse, phase: 'check_link' | 'open_link') => {
    check()
    checkReply(permit, current, phase, attempt)
    const deadline = (permit.expires ?? 0) * 1000

    if (!Number.isFinite(deadline) || deadline <= Date.now()) { throw new SearchInterrupted(stale) }
    await boundedRead(recheck, deadline - Date.now(), () => new SearchInterrupted(stale))
    check()

    if (deadline <= Date.now()) { throw new SearchInterrupted(stale) }
  }

  for (const event of events) { page.guest.addEventListener(event, moved) }
  page.signal?.addEventListener('abort', cancel, { once: true })

  try {
    check()
    const start = await api(prefix + 'open', binding)
    attempt = start.attempt
    await verify(start, 'check_link')
    consume?.()
    const go = await api(prefix + 'go', { ...binding, attempt })
    await verify(go, 'open_link')
    await boundedRead(() => {
      check()
      navigating = true

      return page.guest.loadURL(target)
    }, 15000 - (performance.now() - started), () => new SearchInterrupted('打开文章超时，请核对当前页面。'))
    navigating = false
    page.assertCurrent()

    if (page.signal?.aborted || page.guest.getURL() !== target || page.guest.isLoadingMainFrame?.()) {
      throw new SearchInterrupted('打开后的地址与所选结果不同，已停止。')
    }

    const result = await api(prefix + 'landed', { ...binding, attempt })
    checkReply(result, current, 'landed', attempt)
    attempt = undefined
    page.assertCurrent()

    if (page.guest.getURL() !== target) { throw new SearchInterrupted(stale) }

    return result
  } finally {
    for (const event of events) { page.guest.removeEventListener(event, moved) }
    page.signal?.removeEventListener('abort', cancel)
    cancel()
  }
}
