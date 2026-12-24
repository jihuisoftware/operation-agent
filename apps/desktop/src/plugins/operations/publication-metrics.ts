import type { BrowserExecution } from './browser-execution'
import { READINESS_MS } from './browser-timeouts'
import { BrowserReadinessError, waitForRead } from './browser-wait'

export interface SampleTarget {
  hybrid?: boolean
  note_id: string
  account_id: string
}

// Injected into the isolated document. Return only unambiguous visible counters from the author's post.
export function metricPage(target: SampleTarget) {
  const here = new URL(location.href)

  const visible = (element: HTMLElement) => !element.closest('[hidden],[aria-hidden="true"],[inert]') &&
    Boolean(element.offsetWidth || element.offsetHeight || element.getClientRects().length) &&
    getComputedStyle(element).visibility !== 'hidden'

  const all = (selector: string, root: ParentNode = document) =>
    Array.from(root.querySelectorAll<HTMLElement>(selector)).filter(visible)

  const skipped = { ready: false }

  if (here.origin !== 'https://www.xiaohongshu.com' || here.username || here.password ||
      here.pathname !== '/explore/' + target.note_id ||
      all('.note-unavailable,.note-not-found,.login-container,[class*="captcha"],[class*="verify"]').length) {
    return skipped
  }

  const cards = all('#noteContainer,.note-container,.note-detail')
  const roots = cards.filter(card => !cards.some(other => other !== card && card.contains(other)))

  if (roots.length !== 1) { return skipped }
  const root = roots[0]

  if (root.dataset.noteId && root.dataset.noteId !== target.note_id) { return skipped }
  const onPost = (element: HTMLElement) => !element.closest('.comment-item,.comments-container,[data-comment-id],.recommend-container')
  const authors = all('.author a[href*="/user/profile/"],a.username[href*="/user/profile/"]', root).filter(onPost)

  if (authors.length !== 1) { return skipped }
  const author = new URL(authors[0].getAttribute('href')!, here.href)

  if (author.origin !== here.origin || author.pathname !== '/user/profile/' + target.account_id) { return skipped }

  const counts: Record<string, number> = {}

  const semanticCounter = (key: string) => {
    const label = { likes: '点赞', comments: '评论', saves: '收藏' }[key]

    const matches = all('[aria-label]', root)
      .filter(onPost)
      .map(el =>
        el
          .getAttribute('aria-label')
          ?.trim()
          .match(/^(点赞|评论|收藏)[：:\s]+(0|[1-9]\d*)$/)
      )
      .filter(match => match && match[1] === label)

    if (matches.length === 1 && Number.isSafeInteger(Number(matches[0]![2]))) {counts[key] = Number(matches[0]![2])}
  }

  for (const [key, wrapper] of Object.entries({ likes: 'like-wrapper', comments: 'chat-wrapper', saves: 'collect-wrapper' })) {
    const nodes = all(`.${wrapper} .count`, root).filter(onPost)

    if (!nodes.length && target.hybrid) {
      semanticCounter(key)

      continue
    }

    const text = nodes[0]?.textContent?.trim() ?? ''

    if (nodes.length !== 1 || !/^(?:0|[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+)$/.test(text)) { continue }
    const count = Number(text.replaceAll(',', ''))

    if (Number.isSafeInteger(count)) { counts[key] = count }
  }

  return { ready: Object.keys(counts).length > 0, counts }
}

export async function readMetrics(execution: BrowserExecution, enabled: boolean,
  navigate: (url: string, reload?: boolean) => Promise<void>,
  page: (operation: string, data: Record<string, unknown>) => Promise<any>, sleep?: (ms: number) => Promise<unknown>) {
  const { note_id, account_id } = execution.command.payload

  if (!enabled || !execution.command.read_attempt || !account_id || !/^[a-f0-9]{24}$/.test(note_id)) {
    throw new BrowserReadinessError('本次采样缺少有效账号、作品编号或读取权限')
  }

  await navigate('https://www.xiaohongshu.com/explore/' + note_id, true)
  let previous = ''

  const result = await waitForRead(() => page('collection', { note_id, account_id }), value => {
    const current = value.ready && value.counts ? JSON.stringify(value.counts) : ''
    const stable = Boolean(current && current === previous)
    previous = current

    return stable
  }, READINESS_MS, false, sleep, execution)

  return { state: 'measured', account_id, note_id, counts: result.counts, observed_at: new Date().toISOString() }
}
