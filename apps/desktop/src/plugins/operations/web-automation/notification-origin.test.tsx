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

function setup(supported = true) {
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

      return { matched, text: matched && body.purpose === 'copy' ? reply : undefined }
    }

    throw Error('unexpected')
  }) as Api

  const open = vi.fn(() => true)
  const release = vi.fn(async () => {})
  const back = vi.fn()
  render(
    <NotificationOrigin
      acquire={async () => true}
      api={api}
      back={back}
      guest={guest}
      home={origin + '/'}
      inbox={{ key: 'scope', received: vi.fn(), open }}
      release={release}
      site={site}
      target={target}
      worker="desk"
    />
  )

  return {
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
