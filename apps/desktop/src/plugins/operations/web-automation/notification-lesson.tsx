import {
  Button,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle
} from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import type { CommentInbox } from '../comment-inbox'
import type { Api, Guest } from '../types'

import { type Edit, type Library, manage, NotificationLibrary } from './notification-library'
import { readList } from './notification-list'
import { channelName } from './notification-regions'
import {
  type Action,
  choices,
  describe,
  expiry,
  ListChoices,
  locate,
  type Page,
  path,
  proof,
  type Receipt,
  type Review,
  revisit,
  stale
} from './notification-sections'
import { digest } from './surface'

interface Props {
  api: Api
  guest: Guest
  site: string
  worker: string
  home: string
  acquire: (interrupt: () => boolean) => Promise<boolean>
  release: () => Promise<void>
  back: () => void
  inbox?: CommentInbox
}

function decision({ state, seen, matches }: Receipt): { label: string; action?: Action } {
  if (!state || state.blocked) {
    return { action: 'adopt', label: state ? '用本页重新示范' : '确认列表示范' }
  }

  if (!matches) {
    return { action: 'verify', label: '确认列表变化并冻结' }
  }

  if (state.passes === 2) {
    return { action: 'preview', label: '预览本页评论' }
  }

  if (seen) {
    return { label: '请重新打开同一列表，分别识别并验证两次。每次打开只计一次。' }
  }

  return { action: 'verify', label: '验证本页列表' }
}

function ListProgress({
  page,
  run,
  cancel,
  origin
}: {
  page: Page
  run: (action: Action) => void
  cancel: () => void
  origin: string
}) {
  const [choice, setChoice] = useState<'restore' | 'forget'>()
  const { receipt, sample, preview } = page
  const { state } = receipt
  const { action, label } = decision(receipt)

  return (
    <section className="space-y-2">
      <p className="break-all">
        {channelName(sample.binding.rule.channel)} · 本页 {sample.layout.count} 条 ·{' '}
        {describe(sample.binding.rule, sample)}
      </p>
      {state && (
        <p className="break-all">
          版本 {state.version} · {describe(state.rule, sample)} ·{' '}
          {state.blocked ? '已冻结' : '已验证 ' + state.passes + '/2 次'}
        </p>
      )}
      {receipt.legacy && <p>旧规则没有区分栏目。确认新示范将停用旧规则，各栏目需分别重新验证。</p>}
      {!action && <p role="status">{label}</p>}
      {action === 'preview' && <p>请先在「接收平台通知」中勾选本站，并开启接收评论。预览只在本机显示。</p>}
      <div className="flex flex-wrap gap-2">
        {action && (
          <Button onClick={() => run(action)} size="sm">
            {label}
          </Button>
        )}
        <Button onClick={() => run('locate')} size="sm" variant="outline">
          标出当前栏目
        </Button>
        {sample.group.length > 1 && (
          <Button onClick={() => run('inspect')} size="sm" variant="outline">
            改选栏目
          </Button>
        )}
        {state?.previous && (
          <Button onClick={() => setChoice('restore')} size="sm" variant="outline">
            回退列表规则
          </Button>
        )}
        {state && (
          <Button onClick={() => setChoice('forget')} size="sm" variant="ghost">
            删除列表规则
          </Button>
        )}
      </div>
      {choice && (
        <ConfirmDialog
          confirmLabel={choice === 'restore' ? '恢复并重新验证' : '确认删除'}
          description={
            choice === 'restore' && state?.previous
              ? describe(state.previous, sample) + '。恢复后需重新验证两次。'
              : '删除当前主题和网站账号的列表规则及上个版本，保留已接收的消息。'
          }
          dismissOnConfirm
          onClose={() => setChoice(undefined)}
          onConfirm={() => run(choice)}
          open
          title={choice === 'restore' ? '回退评论列表规则？' : '删除评论列表规则？'}
        />
      )}
      {preview && (
        <Dialog
          onOpenChange={open => {
            if (!open) {
              cancel()
            }
          }}
          open
        >
          <DialogContent className="max-w-md">
            <DialogHeader>
              <DialogTitle>接收到当前主题的消息列表？</DialogTitle>
              <DialogDescription>只保存下列评论供人工处理，跳过已接收的记录，不会自动回复。</DialogDescription>
            </DialogHeader>
            <p className="break-all">
              {origin}
              {sample.pathname} · {channelName(sample.binding.rule.channel)} · 账号 {sample.layout.actor}
            </p>
            <ol className="max-h-[40vh] list-decimal space-y-2 overflow-auto rounded-md border py-3 pr-3 pl-9">
              {preview.rows.map(([id, text]) => (
                <li className="break-words whitespace-pre-wrap" key={id}>
                  {text}
                </li>
              ))}
            </ol>
            <DialogFooter>
              <Button onClick={cancel} variant="ghost">
                取消
              </Button>
              <Button onClick={() => run('receive')}>确认接收 {preview.rows.length} 条</Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      )}
    </section>
  )
}

interface Result {
  added: number
  skipped: number
}

export function NotificationLesson({ api, guest, site, worker, home, acquire, release, back, inbox }: Props) {
  const [page, setPage] = useState<Page>()
  const [candidates, setCandidates] = useState<Page[]>([])
  const [library, setLibrary] = useState<Library>()
  const [marker] = useState(() => crypto.randomUUID())
  const issued = page?.receipt.issued ?? candidates[0]?.receipt.issued ?? library?.issued
  const [received, setReceived] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const runId = useRef({ id: 0 })
  const origin = new URL(home).origin

  function clearViews() {
    setPage(undefined)
    setCandidates([])
    setLibrary(undefined)
  }

  useEffect(() => {
    const session = runId.current

    function clear() {
      session.id++
      clearViews()
      setBusy(false)
      setError('')
      setNotice('')
      setReceived(false)
    }

    const types = ['did-start-navigation', 'did-navigate-in-page', 'render-process-gone']

    for (const event of types) {
      guest.addEventListener(event, clear)
    }

    return () => {
      session.id++

      for (const event of types) {
        guest.removeEventListener(event, clear)
      }
    }
  }, [guest])

  useEffect(() => {
    if (!issued) {
      return
    }

    const timer = setTimeout(
      () => {
        clearViews()
        setNotice('确认已过期，请重新识别。')
      },
      (issued + 90) * 1000 - Date.now()
    )

    return () => clearTimeout(timer)
  }, [issued])

  async function sessionFor(hold: boolean, check: () => void) {
    const { version } = await api<{ version: number }>('/policy')
    check()

    if (hold && !(await acquire(() => false))) {
      throw Error('已有任务正在执行，请稍后再试')
    }

    check()
    const binding = { version, site, worker, local: true as const }

    const lease = await api<{
      generation: number
      notification_lesson?: number
      notification_sections?: number
      notification_library?: number
    }>('/worker/web-check', binding)

    check()

    if (lease.notification_lesson !== 1) {
      throw Error('请使用支持评论教学的配套后台')
    }

    if (lease.notification_sections !== 1) {
      throw Error('当前后台不支持区分评论栏目，请更新后再识别。')
    }

    return {
      api,
      guest,
      origin,
      binding: { ...binding, generation: lease.generation },
      check,
      canManage: lease.notification_library === 1
    }
  }

  function receivedComments(result: Result, check: () => void) {
    if (result.added > 0) {
      inbox?.received()
    }

    check()
    setReceived(true)
    setNotice('新增 ' + result.added + ' 条，跳过 ' + result.skipped + ' 条。请到消息列表人工处理。')
  }

  async function apply(action: Action, prior: Page, session: Awaited<ReturnType<typeof sessionFor>>) {
    const { check } = session

    if (action === 'locate') {
      await locate(session, prior, marker)
      setPage(prior)
      setNotice('已标出列表和一处正文，边框将在 4 秒后消失。')

      return
    }

    const request = await revisit(session, prior)
    const { sample } = prior

    if (action === 'preview' || action === 'receive') {
      const ready = await api<Review>(path, { ...request, action: 'prepare' })
      check()

      if (!ready?.review || ready.issued !== prior.receipt.issued) {
        throw Error(stale)
      }

      const rows = await readList(guest, origin, site, sample, expiry(ready))
      check()

      if (action === 'preview') {
        const fingerprint = await digest(rows)
        check()
        const seal = await api<Review>(path, { ...request, ...proof(ready), action: 'seal', fingerprint })
        check()
        expiry(prior.receipt)
        setPage({ ...prior, preview: { rows, seal } })
      } else {
        if (!prior.preview || JSON.stringify(prior.preview.rows) !== JSON.stringify(rows)) {
          throw Error(stale)
        }

        const result = await api<Result>(path, { ...request, ...proof(prior.preview.seal), action, rows })
        receivedComments(result, check)
      }

      return
    }

    const receipt = await api<Receipt>(path, { ...request, action })
    check()
    setPage({ ...prior, receipt, preview: undefined })
  }

  async function run(action: Action | 'library' | Edit, picked?: Page) {
    const managing = action === 'library' || typeof action === 'object'
    const prior = action === 'inspect' || managing ? undefined : (picked ?? page)

    if (busy || (!managing && action !== 'inspect' && !prior)) {
      return
    }

    const serial = ++runId.current.id

    function check() {
      if (runId.current.id !== serial || !guest.isConnected || guest.closest('[inert]')) {
        throw Error(stale)
      }
    }

    setBusy(true)
    setReceived(false)
    clearViews()
    setNotice('')
    setError('')

    try {
      const session = await sessionFor(action === 'inspect' || action === 'library', check)

      if (managing) {
        const result = await manage(session, action, library)
        check()
        setLibrary(result)

        if (typeof action === 'object') {
          setNotice(action.action === 'pause_list' ? '已停用该栏目规则。' : '已删除该栏目规则。')
        }
      } else if (prior) {
        await apply(action, prior, session)
      } else {
        const pages = await choices(session)
        check()

        if (pages.length === 1) {
          setPage(pages[0])
        } else {
          setCandidates(pages)
        }
      }
    } catch (reason) {
      if (serial === runId.current.id) {
        setError(reason instanceof Error ? reason.message : '结果未确认，请检查消息列表。')
      }
    } finally {
      if (serial === runId.current.id) {
        setBusy(false)
      }
    }
  }

  async function finish(showInbox: boolean) {
    const serial = ++runId.current.id
    setBusy(true)
    clearViews()
    setError('')

    try {
      await release()
    } catch {
      if (serial === runId.current.id) {
        setError('结束接管未确认，请核对当前窗口')
        setBusy(false)
      }

      return
    }

    if (serial !== runId.current.id) {
      return
    }

    setBusy(false)

    if (showInbox && !inbox?.open()) {
      setError('已结束接管。业务、主题或网站已变化，请手动打开消息处理。')

      return
    }

    back()
  }

  return (
    <section aria-label="学习评论通知" className="space-y-2">
      {!library && (
        <p>
          检查登录后，手动打开「收到的评论」等列表。最多 3 栏，每栏 1 到 30
          条带独立编号的纯文字评论。示范和验证只看结构。
        </p>
      )}
      {!page && !library && !candidates.length && <p>找不到原列表时，可以在本站普通页面管理已学栏目。</p>}
      <p>每步请在 90 秒内确认，完成后点「结束接管」。</p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => void run('inspect')} size="sm">
          接管并识别评论列表
        </Button>
        <Button disabled={busy} onClick={() => void run('library')} size="sm" variant="outline">
          接管并管理栏目
        </Button>
        <Button disabled={busy} onClick={back} size="sm" variant="ghost">
          返回网页助手
        </Button>
        <Button disabled={busy} onClick={() => void finish(false)} size="sm" variant="outline">
          结束接管
        </Button>
        {received && inbox && (
          <Button disabled={busy} onClick={() => void finish(true)} size="sm">
            结束接管并查看评论
          </Button>
        )}
      </div>
      {busy && <p role="status">正在核对…</p>}
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {library && <NotificationLibrary library={library} origin={origin} run={edit => void run(edit)} />}
      {candidates.length > 0 && <ListChoices candidates={candidates} choose={entry => void run('locate', entry)} />}
      {page && (
        <ListProgress
          cancel={() => setPage({ ...page, preview: undefined })}
          origin={origin}
          page={page}
          run={action => void run(action)}
        />
      )}
    </section>
  )
}
