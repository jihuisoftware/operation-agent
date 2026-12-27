import { Button, CopyButton } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { boundedRead } from '../browser-timeouts'
import type { CommentTarget } from '../comment-inbox'
import { sensitiveLessonText } from '../lesson-privacy'

import { checkRow } from './notification-list'
import { type EvidenceGrant, verifyResponse } from './notification-receipt'
import { channelName } from './notification-regions'
import { choices, expiry, type Page, path, revisit, stale } from './notification-sections'
import { type LessonProps, openSession } from './notification-session'
import { current } from './surface'

interface Props extends LessonProps {
  target: CommentTarget
}
interface Grant {
  expires: number
  challenge: string
  selector: string
  ticket: string
}
interface Result extends Partial<EvidenceGrant> {
  matched: boolean
  text?: string
}

const mismatch = '无法确认原评论。请检查栏目、编号、原文和遮挡情况，手动滚动到该条后重新核对。'
const hash = /^[0-9a-f]{64}$/
type Session = Awaited<ReturnType<typeof openSession>>

function grantDeadline(permit: Grant, page: Page) {
  const expires = permit.expires * 1000

  if (
    !Number.isFinite(permit.expires) ||
    expires > expiry(page.receipt) ||
    typeof permit.challenge !== 'string' ||
    !hash.test(permit.challenge) ||
    typeof permit.selector !== 'string' ||
    !hash.test(permit.selector) ||
    !/^[a-f0-9]{32}$/.test(permit.ticket)
  ) {
    throw Error(stale)
  }

  return expires
}

function purpose(session: Session, target: CommentTarget, prior?: Page) {
  if (!prior) {
    return 'locate'
  }

  if (target.check_reply && session.canCheckReply) {
    return 'check_reply'
  }

  if (!target.check_reply && target.reviewed) {
    return 'copy'
  }

  throw Error('当前后台不支持核对本人回复，请更新后重新打开原消息。')
}

async function locate(session: Session, target: CommentTarget, marker: string, prior?: Page) {
  const { api, guest, origin, binding, check } = session

  if (!session.canLocateComment) {
    throw Error('当前后台不支持单条定位，请更新后再试。')
  }

  const page = prior ?? (await choices(session)).find(item => item.sample.layout.channel === target.channel)

  if (!page || !page.receipt.matches || page.receipt.state?.passes !== 2 || page.receipt.state.blocked) {
    throw Error('请打开原评论所属的栏目。版式改变或未通过两次验证时，请先回到评论教学。')
  }

  const intent = { message: target.message, match: target.match, purpose: purpose(session, target, prior) }
  const request = { ...(await revisit(session, page)), ...intent }
  const started = performance.now()
  const permit = await api<Grant>(path, { ...request, action: 'comment_begin' })
  check()
  const expires = grantDeadline(permit, page)

  const remaining = () => {
    check()
    const left = Math.min(expires - Date.now(), 5000 - (performance.now() - started))

    if (left <= 0) {
      throw Error(stale)
    }

    return left
  }

  // Neither the message ID nor the server ticket or reply enters the guest.
  const sample = { operation: 'single' as const, expires, challenge: permit.challenge, selector: permit.selector }

  const observe = (proof?: string) =>
    boundedRead(
      () => checkRow(guest, origin, binding.site, page.sample, proof ? { ...sample, marker, proof } : sample),
      remaining(),
      () => Error(stale)
    ).catch(() => {
      throw Error(mismatch)
    })

  const { proof } = await observe()

  if (!proof || !hash.test(proof)) {
    throw Error(mismatch)
  }

  const result = await boundedRead(
    () => api<Result>(path, { ...request, action: 'comment_finish', ticket: permit.ticket, proof }),
    remaining(),
    () => Error(stale)
  )

  if (result?.matched !== true) {
    throw Error(mismatch)
  }

  if (intent.purpose === 'check_reply') {
    const notice = await verifyResponse(session, page.sample, request, sample, proof, result, remaining)

    return { page: undefined, notice, text: '' }
  }

  const { marked } = await observe(proof)
  remaining()

  if (!marked) {
    throw Error(mismatch)
  }

  if (
    prior &&
    (typeof result.text !== 'string' ||
      !result.text.trim() ||
      result.text.length > 500 ||
      sensitiveLessonText(result.text, 'keyword'))
  ) {
    throw Error(stale)
  }

  return { page, text: prior ? result.text : '', notice: '' }
}

export function NotificationOrigin(props: Props) {
  const { guest, target, inbox, release, back } = props
  const [page, setPage] = useState<Page>()
  const [marker] = useState(() => crypto.randomUUID())
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const serial = useRef({ id: 0 })

  useEffect(() => {
    const session = serial.current

    function clear() {
      session.id++
      setBusy(false)
      setError('')
      setNotice('')
      setPage(undefined)
    }

    const types = ['did-start-navigation', 'did-navigate-in-page', 'render-process-gone']

    for (const type of types) {
      guest.addEventListener(type, clear)
    }

    return () => {
      session.id++

      for (const type of types) {
        guest.removeEventListener(type, clear)
      }
    }
  }, [guest])

  useEffect(() => {
    if (!page) {
      return
    }

    const timer = setTimeout(
      () => {
        setPage(undefined)
      },
      (page.receipt.issued + 90) * 1000 - Date.now()
    )

    return () => clearTimeout(timer)
  }, [page])

  async function run(prior?: Page) {
    if (busy) {
      return ''
    }

    const id = ++serial.current.id
    setBusy(true)
    setError('')

    try {
      const url = guest.getURL()

      const check = () => {
        current(guest, url)

        if (id !== serial.current.id || guest.closest('[inert]') || window.document.hidden) {
          throw Error(stale)
        }
      }

      check()
      const session = await openSession(props, !prior, check)
      const result = await locate(session, target, marker, prior)
      check()
      setPage(result.page)
      setNotice(result.notice)

      return result.text ?? ''
    } catch (reason) {
      if (serial.current.id === id) {
        setPage(undefined)
        setError(reason instanceof Error ? reason.message : stale)
      }

      return ''
    } finally {
      if (serial.current.id === id) {
        setBusy(false)
      }
    }
  }

  async function finish() {
    const id = ++serial.current.id
    setBusy(true)
    setPage(undefined)

    try {
      await release()

      if (id !== serial.current.id) {
        return
      }

      if (inbox && !inbox.open(target.message)) {
        setError('当前主题已变化，请重新打开消息处理。')

        return
      }

      back()
    } catch {
      if (id === serial.current.id) {
        setError('结束接管未确认，请核对当前窗口。')
      }
    } finally {
      if (id === serial.current.id) {
        setBusy(false)
      }
    }
  }

  return (
    <section aria-label="核对网站原评论" className="space-y-2">
      <strong>核对原评论 · {channelName(target.channel)}</strong>
      <p>请手动打开收到原评论的列表并检查登录。核对只读取匹配编号的评论，不点击、填写或发送。</p>
      <div className="flex flex-wrap items-center gap-2">
        <Button disabled={busy || !!notice} onClick={() => void run()} size="sm">
          接管并标出原评论
        </Button>
        {target.check_reply && page && (
          <Button disabled={busy} onClick={() => void run(page)} size="sm">
            只读核对本人回复
          </Button>
        )}
        {target.reviewed && page && (
          <CopyButton
            disabled={busy}
            label="重新核对并复制回复"
            onCopyError={() => setError('复制失败，请检查剪贴板权限。')}
            text={() => run(page)}
          >
            重新核对并复制回复
          </CopyButton>
        )}
        <Button disabled={busy} onClick={() => void finish()} size="sm" variant="outline">
          结束接管并返回原评论
        </Button>
        <Button disabled={busy} onClick={back} size="sm" variant="ghost">
          返回网页助手
        </Button>
      </div>
      {busy ? (
        <p role="status">正在核对…</p>
      ) : (
        page && <p role="status">编号和原文一致，原评论已标出 4 秒。请自行核对回复位置。</p>
      )}
      {target.check_reply && page && (
        <p>点击核对本人回复后，助手会比对原评论下本人的公开回复、署名和时间。不会发送内容。</p>
      )}
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert">{error}</p>}
    </section>
  )
}
