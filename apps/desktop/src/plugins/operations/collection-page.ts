import type { BrowserExecution } from './browser-execution'
import { READINESS_MS } from './browser-timeouts'
import { BrowserReadinessError, waitForRead } from './browser-wait'
import type { BrowserCommand } from './types'

type CollectionResult = { ready?: boolean; error?: string; code?: string; urls?: string[]; state?: string; [key: string]: any }

export async function readCollection(payload: BrowserCommand['payload'], enabled: boolean, navigate: (url: string) => Promise<void>,
  read: (operation: string, data: Record<string, unknown>) => Promise<any>, execution: BrowserExecution, sleep?: (ms: number) => Promise<unknown>) {
  if (!payload.account_id || !enabled) { throw new BrowserReadinessError('未确认账号或未开启资料采集') }
  const search = payload.operation === 'search'
  const target = search
    ? `https://www.xiaohongshu.com/search_result?keyword=${encodeURIComponent(payload.keyword)}` : payload.url

  await navigate(target)
  let latest: CollectionResult = {}
  let result: CollectionResult

  try {
    result = await waitForRead(async () => {
      latest = await read('collection', { target, account_id: payload.account_id, limit: payload.limit || 1 })

      return latest
    }, value => value.ready || Boolean(value.error), READINESS_MS, false, sleep, execution)
  } catch (error) {
    // A rendered result list that never carries signed links is a search-side defect, not a note one.
    if (search && latest.code === 'SEARCH_UNAVAILABLE' && latest.reason) { throw new BrowserReadinessError(latest.reason, 'SEARCH_UNAVAILABLE') }
    throw error
  }

  if (result.error && search) {
    // The search action itself failed: that is a retrieval outage, not one note being restricted.
    throw new BrowserReadinessError(result.error, result.code === 'SEARCH_UNAVAILABLE' ? 'SEARCH_UNAVAILABLE' : 'PAGE_UNAVAILABLE')
  }

  if (result.error && result.code === 'NOTE_UNAVAILABLE') {
    // One restricted note must not leave the embedded window on the platform error page.
    if (payload.fallback_url) {
      try { await navigate(payload.fallback_url) } catch { /* the receipt still names the unreachable note */ }
    }

    return { ...result, error: undefined, reason: result.error, state: 'unavailable', account_id: payload.account_id }
  }

  if (result.error) { throw new BrowserReadinessError(result.error, 'PAGE_UNAVAILABLE') }

  return { ...result, account_id: payload.account_id }
}

// Runs in the embedded document. Only the requested search cards or note body leave the page.
export function collectionPage(target: string, limit: number) {
  const here = new URL(location.href)
  const wanted = new URL(target)
  const noteId = (path: string) => path.match(/^\/(?:explore|search_result|discovery\/item)\/([a-f\d]{24})\/?$/i)?.[1]?.toLowerCase()
  const search = wanted.pathname === '/search_result'

  if (here.origin !== 'https://www.xiaohongshu.com' || here.origin !== wanted.origin) {
    return { error: '采集页面已离开小红书', code: search ? 'SEARCH_UNAVAILABLE' : 'NOTE_UNAVAILABLE' }
  }

  if (here.pathname === '/404' || document.querySelector('.note-unavailable,.note-not-found')) {
    if (search) { return { error: '小红书搜索结果页无法访问', code: 'SEARCH_UNAVAILABLE' } }
    const restricted = /300031/.test(location.href) || /当前笔记暂时无法浏览/.test(document.body?.textContent || '')

    return { error: restricted ? '这篇小红书笔记平台侧不可访问（300031）' : '这篇小红书笔记当前不可访问', code: 'NOTE_UNAVAILABLE' }
  }

  if (search) {
    if (here.pathname !== wanted.pathname || here.searchParams.get('keyword') !== wanted.searchParams.get('keyword')) {
      return { error: '当前页面与任务的搜索词不一致', code: 'SEARCH_UNAVAILABLE' }
    }
    const notes = new Map<string, string>()

    for (const section of document.querySelectorAll('section.note-item')) {
      // Search cards render a bare /explore/<id> cover link first and the signed
      // /search_result/<id>?xsec_token=... link after it. Only the signed link can be
      // opened again; the bare link answers 300031 on restricted notes.
      const url = Array.from(section.querySelectorAll<HTMLAnchorElement>('a[href]'))
        .map(anchor => new URL(anchor.getAttribute('href')!, here))
        .filter(link => link.origin === here.origin && noteId(link.pathname) && link.searchParams.get('xsec_token'))
        .sort((a, b) => Number(b.pathname.startsWith('/search_result/')) - Number(a.pathname.startsWith('/search_result/')))
        .at(0)
      const id = url && noteId(url.pathname)

      if (url && id && !notes.has(id)) { notes.set(id, url.href) }
      if (notes.size >= limit) { break }
    }
    const empty = /暂无(?:相关)?(?:笔记|结果)|没有找到相关/.test(document.querySelector('.empty-container,.search-empty,.empty-result')?.textContent || '')

    if (!notes.size && !empty) {
      // Cards may still be hydrating; keep polling until the readiness deadline, then report it
      // as a search-side problem instead of parking on the first bare cover link.
      return { ready: false, code: 'SEARCH_UNAVAILABLE', reason: '搜索结果卡片未带访问令牌（xsec_token），请刷新搜索结果后重试' }
    }

    return { ready: notes.size > 0 || empty, urls: [...notes.values()] }
  }

  if (!noteId(wanted.pathname) || noteId(here.pathname) !== noteId(wanted.pathname)) {
    return { error: '当前页面与任务的笔记链接不一致', code: 'NOTE_UNAVAILABLE' }
  }
  const text = document.querySelector<HTMLElement>('#detail-desc,.note-detail .desc')?.innerText?.trim() || ''
  const title = document.querySelector<HTMLElement>('#detail-title,.note-detail .title')?.innerText?.trim() || ''

  return { ready: Boolean(text), title, text, url: here.origin + '/explore/' + noteId(here.pathname) }
}
