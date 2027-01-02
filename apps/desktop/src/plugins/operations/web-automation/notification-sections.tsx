import { Button } from '@hermes/plugin-sdk'

import type { LibrarySession as Session } from './lesson-library'
import type { Suspension } from './lesson-versions'
import { type CommentRows, inspectLists, type ListRule, type ListSample, markList } from './notification-list'
import { channelName } from './notification-regions'
import { lessonDeadline } from './use-lesson-window'

export interface Review {
  review: string
  issued: number
}

export interface Receipt extends Review {
  pending_changes?: Suspension['changes']
  state: null | { version: number; passes: number; rule: ListRule; blocked?: boolean; previous?: ListRule; suspension?: Suspension }
  legacy?: boolean
  seen: boolean
  matches: boolean
}

export interface Page {
  version: number
  generation: number
  sample: ListSample
  receipt: Receipt
  preview?: { rows: CommentRows; seal: Review }
}

export type Action = 'locate' | 'inspect' | 'adopt' | 'verify' | 'restore' | 'forget' | 'preview' | 'receive'
export const path = '/worker/notification-lesson'
export const stale = '页面、评论、账号或计划已变化，请重新识别。'

export function describe(rule: ListRule, sample: ListSample) {
  const basis = { label: '列表标签', linked: '关联标题', heading: '相邻标题' }[sample.layout.basis]

  const location =
    rule.path_digest === sample.binding.rule.path_digest ? sample.pathname + ' · ' + basis : '其他路径或标题结构'

  const style = { ol: '有序列表', ul: '无序列表', list: '列表区域' }[rule.list]
  const marker = { comment: '评论编号', notification: '通知编号', id: '评论元素编号' }[rule.marker]

  return [location, style, marker, rule.body === 'p' ? '段落正文' : '标记正文'].join(' · ')
}

export function proof({ review, issued }: Review) {
  return { review, issued }
}

interface Result {
  added: number
  skipped: number
}

function checkedCounts(result: Result, count: number) {
  if (!Number.isSafeInteger(result?.added) || !Number.isSafeInteger(result?.skipped) ||
    result.added < 0 || result.skipped < 0 || result.added + result.skipped !== count) {
    throw Error(stale)
  }

  return result
}

export async function receiveOnce(session: Session & { canCheckReceipt: boolean }, request: object, seal: Review, rows: CommentRows) {
  const { api, check } = session
  const evidence = { ...request, ...proof(seal) }
  expiry(seal)

  try {
    const result = await api<Result>(path, { ...evidence, action: 'receive', rows })

    return checkedCounts(result, rows.length)
  } catch {
    // A local transaction may already have committed. Do not read or resend comments.
    check()
    expiry(seal)

    if (!session.canCheckReceipt) { throw Error(stale) }
    const receipt = await api<Result>(path, { ...evidence, action: 'receipt' })

    return checkedCounts(receipt, rows.length)
  }
}

export async function choices({ api, guest, binding, origin, check }: Session): Promise<Page[]> {
  const samples = await inspectLists(guest, origin, binding.site)
  check()
  const request = { ...binding, ...samples[0].binding }

  const replies =
    samples.length === 1
      ? [await api<Receipt>(path, { ...request, action: 'inspect' })]
      : (
          await api<{ choices: Receipt[] }>(path, {
            ...request,
            action: 'choices',
            rule: samples.map(s => s.binding.rule)
          })
        ).choices

  check()

  if (replies?.length !== samples.length || replies.some(row => !row?.review || row.issued !== replies[0].issued)) {
    throw Error(stale)
  }

  expiry(replies[0])

  return samples.map((sample, i) => ({
    version: binding.version,
    generation: binding.generation,
    sample,
    receipt: replies[i]
  }))
}

export function expiry(receipt: Review) {
  return lessonDeadline(receipt.issued)
}

export async function revisit({ guest, binding, origin, check }: Session, page: Page) {
  if (page.version !== binding.version || page.generation !== binding.generation) {
    throw Error(stale)
  }

  expiry(page.receipt)
  const samples = await inspectLists(guest, origin, binding.site)
  check()
  const selected = samples.find(s => s.binding.rule.channel === page.sample.binding.rule.channel)

  if (!selected || JSON.stringify(selected) !== JSON.stringify(page.sample)) {
    throw Error(stale)
  }

  return { ...binding, ...selected.binding, ...proof(page.receipt) }
}

export async function locate(session: Session, page: Page, marker: string) {
  const { api, check, guest, binding, origin } = session
  const request = await revisit(session, page)
  const result = await api<{ ok: true }>(path, { ...request, action: 'locate' })
  check()

  if (!result?.ok) {
    throw Error(stale)
  }

  await markList(guest, origin, binding.site, page.sample, marker, expiry(page.receipt))
  check()
}

function status({ state, matches }: Receipt) {
  if (!state) {
    return '待示范'
  }

  if (state.blocked) {
    return '已冻结'
  }

  if (!matches) {
    return '版式已变化'
  }

  return '已验证 ' + state.passes + '/2 次'
}

export function ListChoices({ candidates, choose }: { candidates: Page[]; choose: (page: Page) => void }) {
  return (
    <section aria-label="可选评论栏目" className="space-y-2">
      <p>
        找到 {candidates.length}{' '}
        个栏目。选择后，绿色框标出列表，橙色框标出一处正文。请对照网页核实，再决定是否示范或预览。
      </p>
      <ul className="space-y-1">
        {candidates.map(page => {
          const { sample, receipt } = page
          const { channel } = sample.binding.rule
          const name = channelName(channel)

          return (
            <li className="space-y-1 rounded-md border p-2" key={channel}>
              <div className="flex flex-wrap items-center justify-between gap-1">
                <strong>
                  {name} · {sample.layout.count} 条
                </strong>
                <Button aria-label={'标出并选择' + name} onClick={() => choose(page)} size="sm" variant="outline">
                  标出并选择
                </Button>
              </div>
              <p className="break-all text-muted-foreground">
                {status(receipt)} · {describe(sample.binding.rule, sample)}
              </p>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
