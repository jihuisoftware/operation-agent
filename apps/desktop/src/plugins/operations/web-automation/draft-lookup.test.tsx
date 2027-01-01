import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { Api, Guest } from '../types'

import { DraftLesson } from './draft-lesson'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.useRealTimers()
})

const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))
const input = () => screen.getByRole('textbox', { name: '普通草稿标题' })
const submit = () => click('查找普通草稿')

async function setup(supported = true) {
  const calls: Record<string, unknown>[] = []
  const home = 'https://desk.example/'
  const issued = Math.floor(Date.now() / 1000)
  const original = { issued, review: 'current' }
  let actor = 'operator'
  let waiting: Promise<void> | undefined
  let badReceipt = false
  const shape = { title: 'title', body: 'body', order: 'title-first', titleLimit: 16, bodyLimit: 100, documentTime: 23 }
  const inspect = vi.fn(async (_code: string) => ({ shape, account: { state: 'logged_in', account_id: actor } }))
  const guest = Object.assign(render(<div />).container, { getURL: () => home + 'posts/new', executeJavaScript: inspect })

  const api = (async (path: string, body: Record<string, unknown>) => {
    if (path === '/policy') {return { version: 2 }}

    if (path === '/worker/web-check') {
      return { draft_lesson: 1, draft_training: 1, draft_lookup: supported ? 1 : undefined, generation: 5 }
    }

    expect(path).toBe('/worker/draft-lesson')
    calls.push(body)
    const state = { version: 1, rule: body.rule, passes: 2 }
    const draft = { title: '较早的茶稿', title_units: 5, body_units: 3, option: 'selected' }

    if (body.action === 'lookup') {
      await waiting

      return {
        ...original,
        issued: badReceipt ? issued + 1 : issued,
        drafts: body.before ? [draft] : [{ ...draft, title: '最近的茶稿', option: 'newer' }],
        next_before: body.before ? null : 80
      }
    }

    if (body.action === 'preview') {
      await waiting

      return { origin: new URL(home).origin, account: actor, title: draft.title, body: '春日记', ticket: 'once' }
    }

    return { ...original, state, can_compare: true, drafts: body.action === 'compare' ? [{ ...draft, title: '训练稿', training_version: 2 }] : undefined }
  }) as Api

  render(<DraftLesson acquire={async () => true} api={api} back={vi.fn()} guest={guest as unknown as Guest}
    home={home} release={vi.fn()} site={'manual-' + 'a'.repeat(32)} worker="desk" />)
  await click('接管并识别空白草稿页')
  await screen.findByText(/字段已验证/)

  return {
    calls, inspect, guest,
    hold: () => {
      let resolve!: () => void
      waiting = new Promise<void>(done => { resolve = done })

      return { resolve, promise: waiting }
    },
    switchAccount: () => { actor = 'other' },
    invalidate: () => { badReceipt = true }
  }
}

it('查询只发给本地后台，翻页后预览带回所选稿件，仍须单独确认填写', async () => {
  const { calls, inspect } = await setup()
  fireEvent.change(input(), { target: { value: ' 茶稿 ' } })
  expect(calls.map(c => c.action)).toEqual(['inspect'])
  await submit()
  await screen.findByText('最近的茶稿')
  await click('下一页')
  await screen.findByText('较早的茶稿')
  expect(screen.queryByText('春日记')).toBeNull()
  expect(calls.slice(1).map(c => [c.query, c.before, c.include_training])).toEqual([['茶稿', 0, undefined], ['茶稿', 80, undefined]])
  await click('预览并核对填写')
  await screen.findByText('春日记')
  expect(calls.at(-1)).toMatchObject({ action: 'preview', option: 'selected', review: 'current' })
  expect(calls.at(-1)).not.toHaveProperty('query')
  expect(calls.map(c => c.action)).toEqual(['inspect', 'lookup', 'lookup', 'preview'])
  expect(JSON.stringify(inspect.mock.calls)).not.toMatch(/茶稿|春日记|selected/)
  expect((screen.getByRole('button', { name: '填写一次' }) as HTMLButtonElement).disabled).toBe(true)
})

it('改查其他标题时隐藏过期选项，敏感查询不离开面板，返回最近稿件能看到候选训练稿', async () => {
  const { calls } = await setup()
  await submit()
  await screen.findByText('最近的茶稿')
  fireEvent.change(input(), { target: { value: '验证码' } })
  expect(screen.queryByText('预览并核对填写')).toBeNull()
  await submit()
  expect(calls).toHaveLength(2)
  await click('返回最近草稿和训练稿')
  await screen.findByText('训练稿')
  expect(calls.at(-1)).toMatchObject({ action: 'compare', include_training: true })
  expect(JSON.stringify(calls)).not.toContain('验证码')
})

it.each(['换号', '换页', '更换回执'])('查找过程中%s不展示旧结果', async mode => {
  const user = await setup()
  const deferred = user.hold()
  await submit()
  await vi.waitFor(() => expect(user.calls.at(-1)?.action).toBe('lookup'))
  await act(async () => {
    if (mode === '换号') {user.switchAccount()}

    if (mode === '换页') {user.guest.dispatchEvent(new Event('did-start-navigation'))}

    if (mode === '更换回执') {user.invalidate()}
    deferred.resolve()
    await deferred.promise
  })

  if (mode !== '换页') {await screen.findByRole('alert')}
  expect(screen.queryByText('最近的茶稿')).toBeNull()
  expect(screen.queryByText('预览并核对填写')).toBeNull()
})

it.each(['hide', 'expire'])('草稿确认离开前台或到期后清除原文和填写许可，重新识别不自动填写 (%s)', async mode => {
  const { calls } = await setup()
  await click('核对本地草稿长度')
  const open = await screen.findByRole('button', { name: '预览并核对填写' })

  if (mode === 'expire') { vi.useFakeTimers({ toFake: ['Date', 'setTimeout', 'clearTimeout'] }) }
  fireEvent.click(open)

  if (mode === 'expire') {
    await vi.waitFor(async () => {
      await act(async () => { await vi.advanceTimersByTimeAsync(1) })
      expect(screen.getByText('春日记')).toBeTruthy()
    })
  } else {
    await screen.findByText('春日记')
  }

  fireEvent.click(screen.getByRole('checkbox'))

  if (mode === 'expire') {
    await act(async () => { await vi.advanceTimersByTimeAsync(91_000) })
  } else {
    const hidden = vi.spyOn(window.document, 'hidden', 'get').mockReturnValue(true)
    fireEvent(window.document, new Event('visibilitychange'))
    hidden.mockReturnValue(false)
    fireEvent(window.document, new Event('visibilitychange'))
  }

  expect(screen.queryByText('春日记')).toBeNull()
  expect(screen.queryByText('填写一次')).toBeNull()
  expect(screen.queryByText('训练稿')).toBeNull()

  if (mode === 'expire') { vi.useRealTimers() }
  await click('接管并识别空白草稿页')
  await screen.findByText(/字段已验证/)
  expect(calls.map(c => c.action)).toEqual(['inspect', 'compare', 'preview', 'inspect'])
})

it('窗口短暂隐藏期间到达的预览回执不能重新展示正文', async () => {
  const { calls, hold } = await setup()
  await click('核对本地草稿长度')
  const pending = hold()
  await click('预览并核对填写')
  await vi.waitFor(() => expect(calls.at(-1)?.action).toBe('preview'))
  const hidden = vi.spyOn(window.document, 'hidden', 'get').mockReturnValue(true)
  fireEvent(window.document, new Event('visibilitychange'))
  hidden.mockReturnValue(false)
  fireEvent(window.document, new Event('visibilitychange'))
  await act(async () => {
    pending.resolve()
    await pending.promise
  })
  expect(screen.queryByText('春日记')).toBeNull()
  expect(screen.queryByText('填写一次')).toBeNull()
})

it('旧后台仍可核对最近稿件，不显示扩展查找', async () => {
  await setup(false)
  expect(screen.queryByText('查找普通草稿')).toBeNull()
  await click('核对本地草稿长度')
  await screen.findByText('训练稿')
})
