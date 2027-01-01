import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { Api, Guest } from '../types'

import { NotificationLesson } from './notification-lesson'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

function deferred<T>() {
  let resolve!: (value: T) => void

  const promise = new Promise<T>(done => {
    resolve = done
  })

  return { promise, resolve }
}

function mount(features = true) {
  const layouts = ['articles:comments', 'videos:comments'].map(channel => ({
    actor: 'reader',
    documentTime: 10,
    basis: 'label',
    list: 'ol',
    body: 'p',
    marker: 'id',
    count: 1,
    channel
  }))

  const issued = Math.floor(Date.now() / 1000)
  const pending = deferred<{ ok: true }>()
  const ready = deferred<{ review: string; issued: number }>()

  const guest = Object.assign(render(<div />).container, {
    getURL: () => 'https://desk.example/talk',
    executeJavaScript: vi.fn(async () => ({ layouts, marked: true, rows: [['r1', '详情']] }))
  }) as unknown as Guest

  const attempts: string[] = []

  const api = (async (route: string, body?: { action: string; rule: object[] }) => {
    if (route === '/policy') {
      return { version: 2 }
    }

    if (route === '/worker/web-check') {
      return { generation: 2, notification_lesson: 1, notification_sections: features ? 1 : undefined }
    }

    if (!body) {
      throw Error('unexpected')
    }

    attempts.push(body.action)

    if (body.action === 'choices') {
      return {
        choices: body.rule.map((rule, i) => ({
          review: 'key' + i,
          issued,
          matches: true,
          state: { rule, passes: 2, version: 1 }
        }))
      }
    }

    if (body.action === 'locate') {
      return pending.promise
    }

    if (body.action === 'prepare') {
      return ready.promise
    }

    throw Error('不应读取')
  }) as Api

  render(
    <NotificationLesson
      acquire={vi.fn(async () => true)}
      api={api}
      back={vi.fn()}
      guest={guest}
      home="https://desk.example/"
      release={vi.fn()}
      site={'manual-' + 'e'.repeat(32)}
      worker="demo"
    />
  )
  fireEvent.click(screen.getByText('接管并识别评论列表'))

  return { guest, attempts, pending, ready, issued }
}

it('旧后台没有分栏能力时不会扫描页面或复用旧授权', async () => {
  const { guest, attempts } = mount(false)
  await screen.findByText(/当前后台不支持区分评论栏目/)
  expect(guest.executeJavaScript).not.toHaveBeenCalled()
  expect(attempts).toEqual([])
})

it('等待标出时换页，迟到的确认不会在新页面绘制、预览或收件', async () => {
  const { guest, attempts, pending } = mount()
  fireEvent.click(await screen.findByRole('button', { name: '标出并选择文章 · 收到的评论' }))
  await vi.waitFor(() => expect(attempts).toEqual(['choices', 'locate']))
  await act(async () => {
    guest.dispatchEvent(new Event('did-start-navigation'))
    pending.resolve({ ok: true })
    await pending.promise
  })
  expect(guest.executeJavaScript).toHaveBeenCalledTimes(2)
  expect(screen.queryByText('预览本页评论')).toBeNull()
  expect(screen.queryByText('标出当前栏目')).toBeNull()
})

it('窗口隐藏后即使立即返回，迟到的许可也不能读取正文或接收评论', async () => {
  const { guest, attempts, pending, ready, issued } = mount()
  pending.resolve({ ok: true })
  fireEvent.click(await screen.findByRole('button', { name: '标出并选择视频 · 收到的评论' }))
  fireEvent.click(await screen.findByRole('button', { name: '预览本页评论' }))
  await vi.waitFor(() => expect(attempts).toEqual(['choices', 'locate', 'prepare']))
  const before = vi.mocked(guest.executeJavaScript).mock.calls.length
  const hidden = vi.spyOn(window.document, 'hidden', 'get').mockReturnValue(true)
  fireEvent(window.document, new Event('visibilitychange'))
  hidden.mockReturnValue(false)
  fireEvent(window.document, new Event('visibilitychange'))
  await act(async () => {
    ready.resolve({ review: 'live', issued })
    await ready.promise
  })
  expect(guest.executeJavaScript).toHaveBeenCalledTimes(before)
  expect(attempts).toEqual(['choices', 'locate', 'prepare'])
  expect(screen.queryByRole('dialog')).toBeNull()
  fireEvent.click(screen.getByText('接管并识别评论列表'))
  await screen.findByRole('button', { name: '标出并选择视频 · 收到的评论' })
  expect(attempts.at(-1)).toEqual('choices')
})

it('读取资格返回时预览已过期，不能请求浏览器返回正文', async () => {
  const { guest, attempts, pending, ready, issued } = mount()
  pending.resolve({ ok: true })
  fireEvent.click(await screen.findByRole('button', { name: '标出并选择视频 · 收到的评论' }))
  fireEvent.click(await screen.findByRole('button', { name: '预览本页评论' }))
  await vi.waitFor(() => expect(attempts).toEqual(['choices', 'locate', 'prepare']))
  expect(guest.executeJavaScript).toHaveBeenCalledTimes(4)
  await act(async () => {
    vi.spyOn(Date, 'now').mockReturnValue((issued + 90) * 1000)
    ready.resolve({ review: 'live', issued })
    await ready.promise
  })
  expect(guest.executeJavaScript).toHaveBeenCalledTimes(4)
  expect(attempts).not.toContain('seal')
  expect(screen.queryByRole('dialog')).toBeNull()
})
