import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { Api, Guest } from '../types'

import { NotificationOrigin } from './notification-origin'
import { digest } from './surface'

const origin = 'https://inbox.example'
const site = 'manual-' + '1'.repeat(32)
const target = { channel: 'main:comments' as const, message: '7'.repeat(64), match: '5'.repeat(64), reviewed: true }
const text = '怎么冲泡这款茶？'
const reply = '先用温水冲泡。'
const ticket = 'a'.repeat(32)
const challenge = 'f'.repeat(64)
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))
const locate = () => click('接管并标出原评论')
const copy = () => click('重新核对并复制回复')
const doc = window.document

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  doc.body.replaceChildren()
  Reflect.deleteProperty(doc, 'getAnimations')
  Reflect.deleteProperty(doc, 'elementFromPoint')
})

function setup(supported = true, checking = false, lost = false) {
  vi.stubGlobal('location', new URL(origin + '/comments'))
  const write = vi.fn(async () => {})
  vi.stubGlobal('hermesDesktop', { writeClipboard: write })
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{ width: 120 }] as unknown as DOMRectList)
  doc.body.innerHTML =
    '<nav><a href="' +
    origin +
    '/profile/owner">我的主页</a></nav>' +
    '<main><ol aria-label="收到的评论"><li data-comment-id="same"><p>' +
    text +
    '</p></li>' +
    '<li data-comment-id="target"><p>' +
    text +
    '</p></li></ol>' +
    '<ul aria-label="收到的回复"><li data-comment-id="other"><p>其他栏目</p></li></ul></main>'
  const field = doc.querySelector<HTMLElement>('[data-comment-id=target] p')!
  const other = vi.fn(() => text)
  const read = vi.fn(() => field.textContent)

  for (const el of doc.querySelectorAll('p')) {
    Object.defineProperty(el, 'innerText', { get: el === field ? read : other })
  }

  vi.spyOn(field, 'getBoundingClientRect').mockReturnValue(new DOMRect(15, 10, 120, 26))
  const cancel = vi.fn()
  const mark = vi.fn(() => ({ cancel }))
  Object.defineProperty(field, 'animate', { configurable: true, value: mark })
  const hit = vi.fn(() => field)
  Object.defineProperty(doc, 'elementFromPoint', { configurable: true, value: hit })
  Object.defineProperty(doc, 'getAnimations', { configurable: true, value: () => [] })
  const returned: unknown[] = []

  const inspect = vi.fn(async (code: string) => {
    const info = await (0, eval)(code)
    returned.push(info)

    return info
  })

  const guest = Object.assign(render(<div />).container, {
    getURL: () => location.href,
    executeJavaScript: inspect
  }) as unknown as Guest

  const calls: Record<string, unknown>[] = []

  let onBegin = () => {}

  let onFinish = () => {}

  const api = (async (path: string, body: Record<string, unknown>) => {
    if (path === '/policy') {
      return { version: 2 }
    }

    if (path === '/worker/web-check') {
      return {
        generation: 7,
        notification_lesson: 1,
        notification_sections: 1,
        notification_reply_check: 1,
        notification_origin: supported ? 1 : undefined
      }
    }

    expect(path).toBe('/worker/notification-lesson')
    calls.push(body)

    if (body.action === 'choices') {
      return {
        choices: (body.rule as unknown[]).map(rule => ({
          issued: Math.floor(Date.now() / 1000),
          review: 'verified-list',
          state: { passes: 2, version: 1, rule },
          matches: true
        }))
      }
    }

    const row = await digest('target')

    if (body.action === 'comment_begin') {
      onBegin()

      return { challenge, selector: await digest([challenge, row]), expires: Date.now() / 1000 + 5, ticket }
    }

    if (body.action === 'comment_finish') {
      onFinish()
      const matched = body.proof === (await digest([challenge, row, text]))

      if (matched && body.purpose === 'check_reply') {
        return { matched, ticket: 'd'.repeat(32), challenge: 'e'.repeat(64), expires: Date.now() / 1000 + 3 }
      }

      return { matched, text: matched && body.purpose === 'copy' ? reply : undefined }
    }

    if (body.action === 'reply_finish') {
      if (lost) {
        throw Error('connection closed')
      }

      return { state: 'matched', at: '2026-11-25T12:30:00Z' }
    }

    throw Error('unexpected')
  }) as Api

  const open = vi.fn(() => true)
  const received = vi.fn()
  const release = vi.fn(async () => {})
  const back = vi.fn()
  render(
    <NotificationOrigin
      acquire={async () => true}
      api={api}
      back={back}
      guest={guest}
      home={origin + '/'}
      inbox={{ key: 'scope', received, open }}
      release={release}
      site={site}
      target={checking ? { ...target, reviewed: false, check_reply: true } : target}
      worker="desk"
    />
  )

  return {
    received,
    field,
    other,
    read,
    mark,
    cancel,
    write,
    calls,
    hit,
    returned,
    inspect,
    guest,
    release,
    open,
    back,
    before: (fn: () => void) => {
      onBegin = fn
    },
    after: (fn: () => void) => {
      onFinish = fn
    }
  }
}

it('同文评论重排仍只标出原编号，复制前另行核对且网站收不到回复和许可', async () => {
  const f = setup()
  expect(f.inspect).not.toHaveBeenCalled()
  f.before(() => {
    const row = f.field.parentElement!
    row.parentElement!.prepend(row)
  })
  await locate()
  await screen.findByText(/编号和原文一致/)
  expect(f.mark).toHaveBeenCalledTimes(1)
  expect(f.write).not.toHaveBeenCalled()
  await copy()
  await waitFor(() => expect(f.write).toHaveBeenCalledWith(reply))
  expect(f.mark).toHaveBeenCalledTimes(2)
  expect(f.other).not.toHaveBeenCalled()
  expect(f.calls.map(b => b.action)).toEqual([
    'choices',
    'comment_begin',
    'comment_finish',
    'comment_begin',
    'comment_finish'
  ])
  expect(f.calls.at(-1)?.purpose).toBe('copy')
  expect(JSON.stringify([f.returned, f.calls])).not.toMatch(/怎么冲泡|先用温水|其他栏目/)
  const scripts = JSON.stringify(f.inspect.mock.calls)

  for (const hidden of [target.message, target.match, ticket, 'verified-list', text, reply]) {
    expect(scripts).not.toContain(hidden)
  }

  await click('结束接管并返回原评论')
  await waitFor(() => expect(f.open).toHaveBeenCalledWith(target.message))
  expect(f.release).toHaveBeenCalledOnce()
})

it.each(['owner', 'private', 'occluded', 'missing', 'duplicate'])('读前发生 %s 不读取任一条正文', async change => {
  const f = setup()
  f.before(() => {
    if (change === 'owner') {
      doc.querySelector('a')!.href = origin + '/profile/other'
    }

    if (change === 'private') {
      doc.querySelector('main')!.setAttribute('data-private', '')
    }

    if (change === 'occluded') {
      f.hit.mockReturnValue(doc.body)
    }

    if (change === 'missing') {
      f.field.parentElement!.dataset.commentId = 'missing'
    }

    if (change === 'duplicate') {
      f.field.parentElement!.dataset.commentId = 'same'
    }
  })
  await locate()
  await screen.findByRole('alert')
  expect(f.read).not.toHaveBeenCalled()
  expect(f.other).not.toHaveBeenCalled()
  expect(f.mark).not.toHaveBeenCalled()
  expect(f.calls.at(-1)?.action).toBe('comment_begin')
})

it.each(['before', 'during', 'navigate'])('已定位后 %s 改变页面不能用旧结果复制', async mode => {
  const f = setup()
  await locate()
  await screen.findByText(/编号和原文一致/)

  if (mode === 'before') {
    f.field.textContent = '已经改文'
  }

  if (mode === 'during') {
    f.after(() => {
      f.field.textContent = '确认期间改文'
    })
  }

  if (mode === 'navigate') {
    f.after(() =>
      act(() => {
        f.guest.dispatchEvent(new Event('did-start-navigation'))
      })
    )
  }

  await copy()
  await waitFor(() => expect(f.calls.at(-1)?.action).toBe('comment_finish'))
  await waitFor(() => expect(screen.queryByText('重新核对并复制回复')).toBeNull())
  expect(f.write).not.toHaveBeenCalled()
  expect(f.mark).toHaveBeenCalledTimes(1)
  expect(f.other).not.toHaveBeenCalled()
})

it('旧版后台缺少单条核对能力时不扫描列表', async () => {
  const f = setup(false)
  await locate()
  await screen.findByRole('alert')
  expect(f.inspect).not.toHaveBeenCalled()
  expect(f.calls).toEqual([])
})

it('网页复用同一行展示另一条评论时立即取消原标记', async () => {
  const f = setup()
  await locate()
  await screen.findByText(/编号和原文一致/)
  f.field.parentElement!.dataset.commentId = 'replacement'
  await waitFor(() => expect(f.cancel).toHaveBeenCalledOnce())
  expect(f.write).not.toHaveBeenCalled()
})

it('只带父编号的另一段正文不足以区分评论与回复', async () => {
  const f = setup(true, true)
  f.field.parentElement!.insertAdjacentHTML(
    'beforeend',
    '<div data-parent-id="other"><p>另一条来源不明的正文</p></div>'
  )
  await locate()
  await waitFor(() => expect(screen.getByRole('alert')).toBeTruthy(), { timeout: 1500 })
  expect(f.calls).toEqual([])
  expect(f.read).not.toHaveBeenCalled()
})

const sent = '2026-11-25T10:00:00Z'
const selfReply = '可以先泡两分钟。'

function websiteReply(lost = false) {
  const f = setup(true, true, lost)
  f.field.parentElement!.insertAdjacentHTML(
    'beforeend',
    '<blockquote aria-label="我的回复" data-reply-id="native-2" data-reply-to="target">' +
      '<a rel="author" href="/profile/owner">我</a><time itemprop="datePublished" datetime="' +
      sent +
      '">刚才</time>' +
      '<p itemprop="text">' +
      selfReply +
      '</p></blockquote>'
  )
  const region = doc.querySelector<HTMLElement>('blockquote')!
  const field = region.querySelector<HTMLElement>('p')!
  const watched = vi.fn(() => field.textContent)
  Object.defineProperty(field, 'innerText', { get: watched })
  const byline = region.querySelector('a')!
  const time = region.querySelector('time')!
  vi.spyOn(byline, 'getBoundingClientRect').mockReturnValue(new DOMRect(15, 50, 40, 15))
  vi.spyOn(time, 'getBoundingClientRect').mockReturnValue(new DOMRect(95, 50, 40, 15))
  vi.spyOn(field, 'getBoundingClientRect').mockReturnValue(new DOMRect(15, 90, 120, 26))
  Object.defineProperty(doc, 'elementFromPoint', {
    configurable: true,
    value: (x: number, y: number) => (y < 40 ? f.field : y < 80 ? (x < 90 ? byline : time) : field)
  })

  return { ...f, region, watched, answer: field }
}

it('用户单独选择后才核对本人回复，网页不返回原文和账号编号', async () => {
  const f = websiteReply()
  await locate()
  await screen.findByText(/编号和原文一致/)
  expect(f.watched).not.toHaveBeenCalled()
  expect(screen.queryByText('重新核对并复制回复')).toBeNull()
  await click('只读核对本人回复')
  await screen.findByText(/网页回复与已复核文字一致/)
  const challenge = 'e'.repeat(64)
  const native = await digest('target')
  const identity = await digest([native, 'native-2'])

  const evidence = {
    identity,
    posted: sent,
    author: await digest([challenge, 'author', await digest('owner')]),
    words: await digest([challenge, 'reply', native, identity, sent, selfReply])
  }

  expect(f.calls.at(-1)).toMatchObject({
    action: 'reply_finish',
    purpose: 'check_reply',
    ticket: 'd'.repeat(32),
    evidence
  })
  expect(JSON.stringify([f.calls, f.returned])).not.toMatch(/怎么冲泡|可以先泡|native-2/)
  expect(JSON.stringify(f.inspect.mock.calls)).not.toContain('d'.repeat(32))
  expect(f.other).not.toHaveBeenCalled()
  expect(f.write).not.toHaveBeenCalled()
})

it.each(['foreign', 'parent', 'time', 'duplicate', 'covered', 'changed', 'draft', 'byline'])(
  '检查自己回复前发生 %s 时停止，不取回复文字',
  async reason => {
    const f = websiteReply()
    await locate()
    await screen.findByText(/编号和原文一致/)
    f.after(() => {
      if (reason === 'draft') {
        f.region.dataset.status = 'pending'
      }

      if (reason === 'byline') {
        Object.defineProperty(doc, 'elementFromPoint', {
          configurable: true,
          value: (_x: number, y: number) => (y < 80 ? f.field : f.answer)
        })
      }

      if (reason === 'foreign') {
        f.region.querySelector('a')!.setAttribute('href', '/profile/other')
      }

      if (reason === 'parent') {
        f.region.dataset.replyTo = 'same'
      }

      if (reason === 'time') {
        f.region.querySelector('time')!.removeAttribute('datetime')
      }

      if (reason === 'duplicate') {
        f.region.after(f.region.cloneNode(true))
      }

      if (reason === 'covered') {
        Object.defineProperty(doc, 'elementFromPoint', { configurable: true, value: () => f.field })
      }

      if (reason === 'changed') {
        f.field.textContent = '新原文'
      }
    })
    await click('只读核对本人回复')
    await screen.findByRole('alert')
    expect(f.watched).not.toHaveBeenCalled()
    expect(f.calls.some(body => body.action === 'reply_finish')).toBe(false)
    expect(f.write).not.toHaveBeenCalled()
  }
)

it('网页比对结果丢失后通知原消息重读，不二次核对或复制', async () => {
  const f = websiteReply(true)
  await locate()
  await screen.findByText(/编号和原文一致/)
  await click('只读核对本人回复')
  await screen.findByText(/核对记录未确认/)
  expect(f.received).toHaveBeenCalledOnce()
  expect(f.calls.filter(body => body.action === 'reply_finish')).toHaveLength(1)
  expect(f.write).not.toHaveBeenCalled()
})
