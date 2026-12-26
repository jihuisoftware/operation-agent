import { Button, ConfirmDialog } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import type { Api, Guest } from '../types'

import { type DraftRule, type DraftSample, inspectDraft } from './draft-fields'
import { current } from './surface'

interface Props {
  api: Api
  guest: Guest
  site: string
  worker: string
  home: string
  acquire: (interrupt: () => boolean) => Promise<boolean>
  release: () => Promise<void>
  back: () => void
}

interface Lesson {
  version: number
  passes: number
  blocked?: boolean
  rule: DraftRule
  previous?: DraftRule
}

interface DraftLength {
  title: string
  title_units: number
  body_units: number
}

interface Receipt {
  can_compare?: boolean
  drafts?: DraftLength[]
  state: Lesson | null
  seen: boolean
  review: string
  issued: number
}

interface Page {
  receipt: Receipt
  sample: DraftSample
  generation: number
  version: number
}

function description(rule: DraftRule) {
  const title = '标题（' + rule.title + '）'
  const body = '正文（' + rule.body + '）'

  return rule.path + ' · ' + (rule.order === 'title-first' ? title + ' → ' + body : body + ' → ' + title)
}

type Action = 'inspect' | 'verify' | 'adopt' | 'forget' | 'restore' | 'compare'

interface ReviewProps {
  page: Page
  busy: boolean
  run: (action: Action) => Promise<void>
}

interface Decision {
  note?: string
  action?: 'adopt' | 'verify'
  label?: string
}

function decision({ sample, receipt: { state, seen } }: Page): Decision {
  if (!state || state.blocked) {
    return { action: 'adopt', label: state ? '保存为新版本' : '确认字段示范' }
  }

  const { rule } = state

  if (
    rule.path !== sample.rule.path ||
    rule.order !== sample.rule.order ||
    rule.title !== sample.rule.title ||
    rule.body !== sample.rule.body
  ) {
    return { action: 'verify', label: '确认变化并冻结', note: '位置或路径与原规则不同。核对变化后将冻结原版本。' }
  }

  if (state.passes === 2) {
    return { note: '字段已验证，仅确认版式，未授予填写或发布权限。' }
  }

  if (seen) {
    return { note: '请重新打开空白编辑页，再识别并验证。同一页面只计一次。' }
  }

  return { action: 'verify', label: '验证当前空白页' }
}

function count(units: number, limit: number) {
  if (limit < 0) {
    return units + '（上限未知）'
  }

  return units + '/' + limit + (units > limit ? '（超出 ' + (units - limit) + '）' : '')
}

function LengthCheck({ page, busy, run }: ReviewProps) {
  const { drafts } = page.receipt
  const { limits } = page.sample

  return (
    <section aria-label="本地草稿长度">
      <Button disabled={busy} onClick={() => void run('compare')} size="sm" variant="outline">
        核对本地草稿长度
      </Button>
      <p>从当前主题最近 10 篇草稿中核对公开稿件。标题仅在本机显示，正文留在本地，网页不会收到稿件。</p>
      {drafts && (
        <div role="status">
          <p>本次核对按网页输入框声明的上限计算，部分表情占两位。网站还可能有其他限制。</p>
          {drafts.length === 0 && <p>没有可核对的公开草稿。</p>}
          <ol className="space-y-1">
            {drafts.map((item, index) => (
              <li className="break-words" key={index}>
                <strong>{item.title}</strong>
                <p>
                  标题 {count(item.title_units, limits.title)} · 正文 {count(item.body_units, limits.body)}
                </p>
              </li>
            ))}
          </ol>
        </div>
      )}
    </section>
  )
}

function DraftReview({ page, busy, run }: ReviewProps) {
  const [choice, setChoice] = useState<'restore' | 'forget'>()
  const state = page.receipt.state
  const { note, action, label } = decision(page)

  return (
    <div className="space-y-2">
      <p>当前页 · {description(page.sample.rule)}</p>
      {state && (
        <p>
          版本 {state.version} · {description(state.rule)} ·{' '}
          {state.blocked ? '已冻结' : '已验证 ' + state.passes + '/2 次'}
        </p>
      )}
      {note && <p role="status">{note}</p>}
      {page.receipt.can_compare && <LengthCheck busy={busy} page={page} run={run} />}
      <div className="flex flex-wrap gap-2">
        {action && (
          <Button disabled={busy} onClick={() => void run(action)} size="sm">
            {label}
          </Button>
        )}
        {state?.previous && (
          <Button disabled={busy} onClick={() => setChoice('restore')} size="sm" variant="outline">
            回退字段规则
          </Button>
        )}
        {state && (
          <Button disabled={busy} onClick={() => setChoice('forget')} size="sm" variant="ghost">
            删除字段规则
          </Button>
        )}
      </div>
      {choice && (
        <ConfirmDialog
          confirmLabel={choice === 'restore' ? '恢复并重新验证' : '确认删除'}
          description={
            choice === 'restore' && state?.previous
              ? description(state.previous) + '。恢复后需重新验证两次。'
              : '删除当前主题和网站账号的字段规则及上个版本，保留网站和本地稿件。'
          }
          dismissOnConfirm
          onClose={() => setChoice(undefined)}
          onConfirm={() => void run(choice)}
          open
          title={choice === 'restore' ? '回退草稿字段规则？' : '删除草稿字段规则？'}
        />
      )}
    </div>
  )
}

export function DraftLesson({ api, guest, site, worker, home, acquire, release, back }: Props) {
  const [page, setPage] = useState<Page>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const sequence = useRef({ id: 0 })

  useEffect(() => {
    const lifecycle = sequence.current

    function clear() {
      lifecycle.id++
      setPage(undefined)
      setBusy(false)
      setError('')
    }

    const types = ['did-start-navigation', 'did-navigate-in-page', 'render-process-gone']

    for (const event of types) {
      guest.addEventListener(event, clear)
    }

    return () => {
      lifecycle.id++

      for (const event of types) {
        guest.removeEventListener(event, clear)
      }
    }
  }, [guest])

  async function run(action: Action) {
    if (busy || (action !== 'inspect' && !page)) {
      return
    }

    const id = ++sequence.current.id
    setBusy(true)
    setError('')
    setPage(undefined)

    try {
      const href = guest.getURL()
      const origin = new URL(home).origin

      const check = () => {
        current(guest, href)

        if (sequence.current.id !== id || guest.closest('[inert]') || window.document.hidden) {
          throw Error('当前页面已切换')
        }
      }

      check()
      const version = (await api<{ version: number }>('/policy')).version
      check()

      if (action === 'inspect' && !(await acquire(() => false))) {
        throw Error('已有任务正在执行，请稍后再试')
      }

      check()
      const binding = { site, worker, version, local: true }
      const lease = await api<{ generation: number; draft_lesson?: number }>('/worker/web-check', binding)
      check()

      if (lease.draft_lesson !== 1) {
        throw Error('请使用支持草稿教学的配套后台')
      }

      const sample = await inspectDraft(guest, origin, site)
      check()

      const generation = lease.generation
      const prior = action === 'inspect' ? undefined : page

      if (
        prior &&
        (prior.generation !== generation ||
          prior.version !== version ||
          JSON.stringify(prior.sample) !== JSON.stringify(sample))
      ) {
        throw Error('页面、账号或计划已变化，请重新识别')
      }

      const receipt = await api<Receipt>('/worker/draft-lesson', {
        ...binding,
        generation,
        action,
        principal: sample.principal,
        sample: sample.sample,
        rule: sample.rule,
        ...(prior ? { review: prior.receipt.review, issued: prior.receipt.issued } : {})
      })

      check()
      setPage({ sample, generation, version, receipt })
    } catch (reason) {
      if (sequence.current.id === id) {
        setError(reason instanceof Error ? reason.message : '结果未确认，请重新识别')
      }
    } finally {
      if (sequence.current.id === id) {
        setBusy(false)
      }
    }
  }

  return (
    <section aria-label="草稿字段教学" className="space-y-2">
      <p>请先检查登录，在本站手动打开空白编辑页。只识别标题和正文的位置，不填写、不发送、不截图，也不调用模型。</p>
      <p>支持 /drafts/new、/draft/new、/articles/new、/posts/new。每次识别后请在 90 秒内确认，完成后点「结束接管」。</p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => void run('inspect')} size="sm">
          接管并识别空白草稿页
        </Button>
        <Button disabled={busy} onClick={back} size="sm" variant="ghost">
          返回网页助手
        </Button>
        <Button
          disabled={busy}
          onClick={() => {
            setPage(undefined)
            setBusy(true)
            void release()
              .then(back)
              .catch(() => setError('结束接管未确认，请核对当前窗口'))
              .finally(() => setBusy(false))
          }}
          size="sm"
          variant="outline"
        >
          结束接管
        </Button>
      </div>
      {error && <p role="alert">{error}</p>}
      {page && <DraftReview busy={busy} key={page.receipt.review} page={page} run={run} />}
    </section>
  )
}
