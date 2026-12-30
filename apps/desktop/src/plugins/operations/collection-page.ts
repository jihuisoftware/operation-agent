import type { BrowserExecution } from './browser-execution'
import { READINESS_MS } from './browser-timeouts'
import { BrowserReadinessError, waitForRead } from './browser-wait'
import { metricPage, readMetrics } from './publication-metrics'
import { runReadSearch, type SearchObservation } from './read-search'
import type { BrowserCommand } from './types'

type CollectionResult = { observation?: SearchObservation; ready?: boolean; error?: string; code?: string; urls?: string[]; state?: string; [key: string]: any }

interface WebReader {
  navigate: (url: string) => Promise<void>
  read: (operation: string, data: Record<string, unknown>) => Promise<CollectionResult>
  execution: BrowserExecution
  sleep?: (ms: number) => Promise<unknown>
}

const origin = 'https://www.xiaohongshu.com'

export function collectionScript(data: Record<string, unknown>, hybrid = false) {
  if (data.note_id) {
    return `(${metricPage.toString()})(${JSON.stringify({ note_id: data.note_id, account_id: data.account_id, hybrid })})`
  }

  return `(${collectionPage.toString()})(${JSON.stringify(data.target)},${JSON.stringify(data.limit)},${hybrid},${data.peer === true},${JSON.stringify(data.account_id)},${data.studyImages === true})`
}

export function readInventory(execution: BrowserExecution, modules: Record<string, boolean>,
  navigate: (url: string, reload?: boolean) => Promise<void>, page: WebReader['read'], sleep?: WebReader['sleep']) {
  const payload = execution.command.payload

  return payload.readonly_inventory === 'xiaohongshu_metrics'
    ? readMetrics(execution, modules.analytics, navigate, page, sleep)
    : readCollection(payload, payload.readonly_inventory === 'xiaohongshu_peers' ? modules.peer_study : modules.research, navigate, page, execution, sleep)
}

function noteId(value: string) {
  const url = new URL(value)
  const id = url.pathname.match(/^\/(?:explore|search_result|discovery\/item)\/([a-f\d]{24})\/?$/i)?.[1]

  if (url.origin !== origin || url.username || url.password || !id) {
    throw new BrowserReadinessError('采集链接与小红书笔记不匹配')
  }

  return id.toLowerCase()
}

async function inspect(reader: WebReader, target: string, account: string, limit: number, search: boolean) {
  const { navigate, read, execution, sleep } = reader
  await navigate(target)

  return waitForRead(
    () => read('collection', { target, account_id: account, limit, peer: execution.command.payload.readonly_inventory === 'xiaohongshu_peers',
      studyImages: !search && Boolean(execution.command.payload.study_images) }),
    value => value.ready === true || Boolean(value.error), READINESS_MS, search, sleep, execution
  )
}

async function webSearch(reader: WebReader, payload: BrowserCommand['payload']) {
  let urls: string[] = []
  let samples: unknown

  const observation = await runReadSearch({ keyword: payload.keyword, limit: payload.limit ?? 1 }, {
    platform: 'xiaohongshu',
    assertCurrent: () => reader.execution.assert(),
    search: async ({ keyword, limit }) => {
      const path = payload.readonly_inventory === 'xiaohongshu_peers' ? '/search_result/' : '/search_result'
      const result = await inspect(reader, origin + path + '?keyword=' + encodeURIComponent(keyword), payload.account_id, limit, true)

      if (result.error) {
        throw new BrowserReadinessError(result.error, result.code === 'SEARCH_UNAVAILABLE' ? 'SEARCH_UNAVAILABLE' : 'PAGE_UNAVAILABLE')
      }

      if (!result.ready || !Array.isArray(result.urls)) {
        if (result.missingToken) { throw new BrowserReadinessError('搜索结果卡片未带访问令牌（xsec_token），请刷新搜索结果后重试', 'SEARCH_UNAVAILABLE') }
        throw new BrowserReadinessError('等待小红书搜索结果加载超时，请刷新搜索结果后重试')
      }

      urls = result.urls
      samples = result.samples

      return urls.map(noteId)
    }
  })

  return { ready: true, urls, observation, account_id: payload.account_id, ...(samples ? { samples } : {}) }
}

export async function readCollection(payload: BrowserCommand['payload'], enabled: boolean, navigate: WebReader['navigate'],
  read: WebReader['read'], execution: BrowserExecution, sleep?: WebReader['sleep']): Promise<CollectionResult> {
  if (!payload.account_id || !enabled) {
    throw new BrowserReadinessError(payload.readonly_inventory === 'xiaohongshu_peers'
      ? '未确认账号或未开启运营研究' : '未确认账号或未开启资料采集')
  }

  const reader = { navigate, read, execution, sleep }

  if (payload.operation === 'search') { return webSearch(reader, payload) }

  if (payload.operation !== 'read') { throw new BrowserReadinessError('未知的采集操作') }

  noteId(payload.url)
  const result = await inspect(reader, payload.url, payload.account_id, 1, false)

  if (result.error && result.code === 'NOTE_UNAVAILABLE') {
    // One restricted note must not leave the embedded window on the platform error page.
    if (payload.fallback_url) {
      const fallback = new URL(payload.fallback_url)

      if (fallback.origin === origin && !fallback.username && !fallback.password && fallback.pathname === '/search_result') {
        if (payload.readonly_inventory === 'xiaohongshu_peers') { fallback.pathname = '/search_result/' }

        try { await navigate(fallback.href) } catch { /* the receipt still names the unreachable note */ }
      }
    }

    return { ...result, error: undefined, reason: result.error, state: 'unavailable', account_id: payload.account_id }
  }

  if (result.error) { throw new BrowserReadinessError(result.error, 'PAGE_UNAVAILABLE') }

  return { ...result, account_id: payload.account_id }
}

// Runs in the embedded document. Only the requested search cards or note body leave the page.
export function collectionPage(target: string, limit: number, hybrid=false, peer=false, account?: string, studyImages=false) {
  const here = new URL(location.href)
  const wanted = new URL(target)
  const noteId = (path: string) => path.match(/^\/(?:explore|search_result|discovery\/item)\/([a-f\d]{24})\/?$/i)?.[1]?.toLowerCase()
  const search = /^\/search_result\/?$/.test(wanted.pathname)

  if (here.origin !== 'https://www.xiaohongshu.com' || here.origin !== wanted.origin) {
    return { error: '采集页面已离开小红书', code: search ? 'SEARCH_UNAVAILABLE' : 'NOTE_UNAVAILABLE' }
  }

  if (here.pathname === '/404' || document.querySelector('.note-unavailable,.note-not-found')) {
    if (search) { return { error: '小红书搜索结果页无法访问', code: 'SEARCH_UNAVAILABLE' } }
    const restricted = /300031/.test(location.href) || /当前笔记暂时无法浏览/.test(document.body?.textContent || '')

    return { error: restricted ? '这篇小红书笔记平台侧不可访问（300031）' : '这篇小红书笔记当前不可访问', code: 'NOTE_UNAVAILABLE' }
  }

  function searchCards() {
    const terms = here.searchParams.getAll('keyword')

    if (!/^\/search_result\/?$/.test(here.pathname) || terms.length !== 1 || terms[0] !== wanted.searchParams.get('keyword')) {
      return { error: '当前页面与任务的搜索词不一致', code: 'SEARCH_UNAVAILABLE' }
    }

    const notes = new Map<string, string>()
    const samples = new Map<string, { id: string; likes: string }>()
    let noteLinkCount = 0

    const cards = document.querySelectorAll('section.note-item')
    const fallback = hybrid && !cards.length

    const candidates = fallback
      ? document.querySelectorAll('main [data-note-id], [role="main"] article.note-card, .feeds-container .note-item')
      : cards

    const acceptCard = (section: Element) => {
      if (
        (fallback || peer) &&
        (section.closest('form,nav,aside,[hidden],[aria-hidden="true"],[data-ad],[data-sponsored]') ||
          !section.getClientRects().length)
      ) {
        return false
      }

      return true
    }

    const sameCard = (section: Element, links: URL[], id: string | undefined) => {
      if (
        (fallback || peer) &&
        (new Set(links.map(link => noteId(link.pathname))).size !== 1 ||
          (section.hasAttribute('data-note-id') && section.getAttribute('data-note-id') !== id))
      ) {
        return false
      }

      return true
    }

    function extractCards() {
      for (const section of candidates) {
        if (!acceptCard(section)) {continue}

        // Search cards render a bare /explore/<id> cover link first and the signed
        // /search_result/<id>?xsec_token=... link after it. Only the signed link can be
        // opened again; the bare link answers 300031 on restricted notes.
        const links = Array.from(section.querySelectorAll<HTMLAnchorElement>('a[href]'))
          .map(anchor => new URL(anchor.getAttribute('href')!, here))
          .filter(link => link.origin === here.origin && noteId(link.pathname))

        noteLinkCount += links.length

        const url = links
          .filter(link => link.searchParams.get('xsec_token'))
          .sort(
            (a, b) =>
              Number(b.pathname.startsWith('/search_result/')) - Number(a.pathname.startsWith('/search_result/'))
          )
          .at(0)

        const id = url && noteId(url.pathname)

        if (!sameCard(section, links, id)) {continue}

        if (url && id && !notes.has(id)) {
          if (peer) {
            const author = section.querySelector<HTMLAnchorElement>('a[href*="/user/profile/"]')

            if (author && new URL(author.getAttribute('href')!, here).pathname.split('/')[3] === account) { continue }
            const counts = section.querySelectorAll('.like-wrapper .count,.like-wrapper .like-count,[data-like-count]')
            const value = counts.length === 1 ? counts[0].getAttribute('data-like-count') || counts[0].textContent : ''
            const likes = value?.trim().replaceAll(',', '') || ''
            samples.set(id, { id, likes: /^\d{1,10}(?:\.\d{1,2})?[万亿]?\+?$/.test(likes) ? likes : '' })
          }

          notes.set(id, url.href)
        }

        if (notes.size >= (peer ? 40 : limit)) {
          break
        }
      }
    }

    extractCards()
    const empty = /暂无(?:相关)?(?:笔记|结果)|没有找到相关/.test(document.querySelector('.empty-container,.search-empty,.empty-result')?.textContent || '')

    if (!notes.size && !empty) {
      return { ready: false, missingToken: noteLinkCount > 0 }
    }

    if (peer) {
      const count = (value: string) => value === '' ? -1 : Number.parseFloat(value) *
        (value.includes('亿') ? 100000000 : value.includes('万') ? 10000 : 1)

      const ranked = [...samples.values()].sort((a, b) => count(b.likes) - count(a.likes)).slice(0, limit)

      return { ready: true, urls: ranked.map(sample => notes.get(sample.id)!), samples: ranked }
    }

    return { ready: notes.size > 0 || empty, urls: [...notes.values()] }
  }

  if (search) { return searchCards() }

  if (!noteId(wanted.pathname) || noteId(here.pathname) !== noteId(wanted.pathname)) {
    return { error: '当前页面与任务的笔记链接不一致', code: 'NOTE_UNAVAILABLE' }
  }

  function readBody() {
    const candidates = hybrid
      ? [
          ...document.querySelectorAll<HTMLElement>(
            '#noteContainer [itemprop="articleBody"],main article[data-note-id] [itemprop="articleBody"]'
          )
        ].filter(
          el =>
            el.getClientRects().length &&
            !el.closest('aside,nav,.comments-container,[hidden],[aria-hidden=true]') &&
            el.closest('[data-note-id]')?.getAttribute('data-note-id') === noteId(wanted.pathname)
        )
      : []

    const text =
      document.querySelector<HTMLElement>('#detail-desc,.note-detail .desc')?.innerText?.trim() ||
      (candidates.length === 1 ? candidates[0].innerText.trim() : '')

    return text
  }

  const text = readBody()
  const title = document.querySelector<HTMLElement>('#detail-title,.note-detail .title')?.innerText?.trim() || ''

  const pictures = () => {
    const urls = new Set<string>()
    const root = document.querySelector('#noteContainer,.note-detail')
    if (!root || root.querySelector('video')) { return [] }
    const bound = root.getAttribute('data-note-id')
    if (bound && bound !== noteId(here.pathname)) { return [] }
    for (const image of root.querySelectorAll<HTMLImageElement>('.swiper-slide img, .media-container img.note-slider-img')) {
      if (image.closest('aside,nav,.comments-container,.author,[hidden],[aria-hidden=true]')) { continue }
      const link = image.currentSrc || image.src
      if (/^https:\/\/[a-z0-9-]+(?:\.[a-z0-9-]+)*\.xhscdn\.com\/[a-zA-Z0-9_!/.-]{1,600}$/.test(link) && !link.includes('..')) {
        urls.add(link)
      }
      if (urls.size === 2) { break }
    }
    return [...urls]
  }

  return { ready: Boolean(text), title, text, url: here.origin + '/explore/' + noteId(here.pathname),
    ...(peer && studyImages ? { peer_images: pictures() } : {}) }
}
