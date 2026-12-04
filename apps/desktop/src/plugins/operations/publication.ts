import type { BrowserExecution } from './browser-execution'
import { READINESS_MS } from './browser-timeouts'
import type { BrowserTrace } from './browser-trace'
import { waitForRead } from './browser-wait'

export interface PublicationIO {
  execution?: BrowserExecution
  read: (operation: string, payload: Record<string, any>) => Promise<any>
  navigate: (url: string) => Promise<void>
  trace: BrowserTrace
  sleep?: (ms: number) => Promise<unknown>
  images: (urls: string[]) => Promise<{ state: string; evidence: string }>
}
export interface PublicationBaseline { ids: string[]; captured_at: string; account_id: string }

export async function publicationBaseline(io: PublicationIO, payload: Record<string, any>): Promise<PublicationBaseline> {
  return io.trace.step('baseline', async () => {
    await io.navigate(`https://www.xiaohongshu.com/user/profile/${encodeURIComponent(payload.account_id)}`)
    const list = await waitForRead(() => io.read('notes', payload), value => value.ready, READINESS_MS, false, io.sleep, io.execution)

    return { ids: list.notes.map((n: { id: string }) => n.id), captured_at: new Date().toISOString(), account_id: payload.account_id }
  })
}

/** Submission is never called here, including when discovery is ambiguous or delayed. */
export async function resolvePublication(io: PublicationIO, payload: Record<string, any>, receipt: Record<string, any>, baseline?: PublicationBaseline) {
  // Old read failures stay in their command history, not in a fresh successful observation.
  const prior = { ...receipt }
  delete prior.error
  delete prior.candidate_count
  delete prior.manager_filters
  delete prior.error_code
  const pending = { ...prior, state: receipt.state === 'unknown' ? 'unknown' : 'submitted', baseline,
    publication: { execution: receipt.state === 'unknown' ? 'unknown' : 'submitted', platform: 'unknown', content: 'unknown' } }

  let target = receipt.url || payload.result_url

  const isNote = (url: string) => {
    try {
      const parsed = new URL(url)

      return parsed.protocol === 'https:' && parsed.hostname === 'www.xiaohongshu.com' && /^\/explore\/[^/]+$|^\/user\/profile\/[^/]+\/[^/]+$/.test(parsed.pathname)
    } catch { return false }
  }

  if (!target || !isNote(target)) {
    if (!baseline || baseline.account_id !== payload.account_id) { return { ...pending, evidence: '缺少提交前笔记列表，不能把历史笔记认作本次发布' } }

    let found = await io.trace.step('discover', async () => {
      await io.navigate(`https://www.xiaohongshu.com/user/profile/${encodeURIComponent(payload.account_id)}`)
      const list = await waitForRead(() => io.read('notes', payload), r => r.ready && r.notes.some((n: { id: string }) => !baseline.ids.includes(n.id)), READINESS_MS, true, io.sleep, io.execution)

      const candidates = (list.notes || []).filter((n: { id: string; title: string }) => !baseline.ids.includes(n.id) &&
        (n.title === payload.content.title || normalizePrefix(payload.content.body, n.title)))

      return { candidates }
    })

    let checked: string[] = []
    let sawTitle = false
    if (!found.candidates.length) {
      const manager = await io.trace.step('platform_status', () => discoverInManager(io, payload, baseline))
      found = manager
      checked = manager.checked
      sawTitle = manager.sawTitle
    }

    if (found.candidates.length !== 1) {
      const evidence = sawTitle && !found.candidates.length ? '创作中心找到同标题记录，系统将继续核对笔记身份' : found.candidates.length ? '发现多个相似候选，系统将继续核对笔记身份' :
        checked.length ? '创作中心已检查' + checked.join('、') + '；尚未定位到可验证的目标笔记' :
        '尚未获得可识别的目标笔记，系统将继续只读核对'
      return {...pending, error_code:sawTitle || found.candidates.length ? 'AMBIGUOUS_PUBLICATION' : 'PUBLICATION_NOT_VISIBLE',
        evidence, candidate_count:found.candidates.length, manager_filters:checked}
    }

    target = found.candidates[0].url
  }

  return io.trace.step('verify_publication', async () => {
    await io.navigate(target)
    const detail = await waitForRead(() => io.read('inspect', payload), r => r.ready, READINESS_MS, true, io.sleep, io.execution)

    if (!detail.ready) { return { ...pending, url: target, evidence: '笔记详情尚未加载，等待后续核对' } }
    const textMatches = Object.values(detail.checks).every(Boolean)
    const images = textMatches ? await io.images(detail.images) : { state: 'unknown', evidence: '文本不一致，未继续核对图片' }
    const content = !textMatches ? 'mismatch' : images.state === 'matched' ? 'matched' : 'incomplete'
    let platform = detail.platform
    let platformCheck: Record<string, any> | undefined

    if (platform === 'unknown') {
      await io.navigate('https://creator.xiaohongshu.com/new/note-manager?source=official')
      const manager = await io.trace.step('platform_status', async () => {
        const request = { ...payload, note_id: detail.id, images: detail.images }
        let value = await waitForRead(() => io.read('manager', request), r => r.ready, READINESS_MS, true, io.sleep, io.execution)
        if (value.platform === 'unknown') {
          const selected = await io.trace.step('published_filter', async () => {
            const selection = await io.read('manager_select_published', request)
            return selection.selected ? { ...selection, probe: await io.read('manager', request) } : selection
          })
          if (selected.selected) {
            value = selected.probe.platform !== 'unknown' ? selected.probe : await waitForRead(() => io.read('manager', request), r => r.ready && r.platform !== 'unknown', READINESS_MS, true, io.sleep, io.execution)
          } else { value = { ...value, filter: selected } }
        }
        return value.platform && value.platform !== 'unknown' ? value : { ...value, error_code: 'PLATFORM_STATUS_UNCONFIRMED' }
      })
      platformCheck = manager
      platform = manager.platform || 'unknown'
    }

    return { ...pending, url: detail.url, note_id: detail.id, actual: detail.actual, platform_check: platformCheck, checks: { ...detail.checks, images },
      state: content === 'matched' && platform === 'published' ? 'published' : 'submitted',
      publication: { execution: 'verified', platform, content },
      evidence: content === 'mismatch' ? '实际笔记与批准内容不一致，保留原笔记并转待处理' : `作者与全文已核对；${images.evidence}；平台状态：${platform}` }
  })
}

async function discoverInManager(io: PublicationIO, payload: Record<string, any>, baseline: PublicationBaseline) {
  await io.navigate('https://creator.xiaohongshu.com/new/note-manager?source=official')
  const read = () => io.read('manager_discover', {...payload, baseline})
  const first = await waitForRead(read, r => r.ready, READINESS_MS, true, io.sleep, io.execution)
  let sawTitle = first.title_matches > 0
  const checked: string[] = []
  const candidates = new Map<string, {id:string;url:string}>()
  for (const item of first.candidates || []) candidates.set(item.id, item)
  for (const [filter, label] of [['published','已发布'], ['reviewing','审核中'], ['rejected','未通过']]) {
    const selection = await io.read('manager_select_filter', {filter})
    if (!selection?.selected) continue
    // The selected tab changes before its list finishes repainting.
    await (io.sleep || (ms => new Promise(resolve => setTimeout(resolve, ms))))(700)
    const list = await waitForRead(read, r => r.ready, 5000, true, io.sleep, io.execution)
    if (!list.ready) continue
    checked.push(label)
    sawTitle ||= list.title_matches > 0
    for (const item of list.candidates || []) candidates.set(item.id, item)
  }
  return {checked, sawTitle, candidates:[...candidates.values()]}
}

function normalizePrefix(body: string, title: string) {
  const compact = (value: string) => value.replace(/\s+/g, '')

  return compact(title).length >= 15 && compact(body).startsWith(compact(title))
}


export function submissionReceipt(receipt: Record<string, any>, baseline: PublicationBaseline) {
  const state = receipt.state === 'unknown' ? 'unknown' : 'submitted'

  return { ...receipt, baseline, state,
    publication: { execution: state, platform: 'unknown', content: 'unknown' },
    evidence: receipt.evidence || '发布回执已取得，后续使用独立只读任务核对' }
}
