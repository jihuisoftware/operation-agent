import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { Api, Guest } from '../types'

import { NotificationLesson } from './notification-lesson'

afterEach(cleanup)

function setup(supported = true, allChannels = false) {
  const calls: Record<string, unknown>[] = []
  const old = { channel: 'legacy', version: 1, passes: 0, blocked: true, erase: 'old' }
  const active = { channel: 'articles:replies', version: 3, passes: 2, blocked: false, pause: 'freeze', erase: 'erase' }
  let generation = 2
  let pause = false

  const guest = Object.assign(render(<div />).container, {
    getURL: () => 'https://desk.example/',
    executeJavaScript: vi.fn(async () => ({ actor: 'local-member', documentTime: 51 }))
  }) as unknown as Guest

  const api = (async (path: string, body: Record<string, unknown>) => {
    if (path === '/policy') {
      return { version: 4 }
    }

    if (path === '/worker/web-check') {
      return {
        generation,
        notification_lesson: 1,
        notification_sections: 1,
        notification_library: supported ? 1 : undefined
      }
    }

    calls.push(body)

    if (body.action === 'pause_list') {
      pause = true
      throw Error('unconfirmed')
    }

    return {
      issued: Math.floor(Date.now() / 1000),
      items: allChannels
        ? [
            old,
            ...['main', 'articles', 'videos', 'posts'].flatMap(area =>
              ['comments', 'replies', 'combined'].map(purpose => ({ ...active, channel: area + ':' + purpose }))
            )
          ]
        : [old, pause ? { ...active, blocked: true, pause: undefined } : active]
    }
  }) as Api

  render(
    <NotificationLesson
      acquire={vi.fn(async () => true)}
      api={api}
      back={vi.fn()}
      guest={guest}
      home="https://desk.example/"
      release={vi.fn()}
      site={'manual-' + 'f'.repeat(32)}
      worker="desk"
    />
  )
  const open = () => fireEvent.click(screen.getByText('接管并管理栏目'))
  open()

  return { calls, guest, open, replaceHold: () => generation++ }
}

it('按栏目独立确认，停用请求丢失回执后只重读，已停用栏目不再提供停用入口', async () => {
  const { calls, open } = setup()
  const pause = await screen.findByRole('button', { name: '停用文章 · 收到的回复' })
  expect(screen.getByText('旧版单列表')).toBeTruthy()
  expect(screen.queryByRole('button', { name: '停用旧版单列表' })).toBeNull()
  fireEvent.click(pause)
  fireEvent.click(await screen.findByRole('button', { name: '确认停用规则' }))
  await screen.findByText(/变更结果未确认/)
  expect(calls.map(c => c.action)).toEqual(['library', 'pause_list'])
  expect(calls[1]).toMatchObject({ channel: 'articles:replies', review: 'freeze' })
  expect(JSON.stringify(calls)).not.toMatch(/local-member|desk.example|rows|rule/)
  open()
  await screen.findByText('版本 3 · 已停用')
  expect(calls.map(c => c.action)).toEqual(['library', 'pause_list', 'library'])
})

it('接管变更后不能确认之前发起的规则删除，换页会关闭管理确认框', async () => {
  const { calls, guest, open, replaceHold } = setup()
  fireEvent.click(await screen.findByRole('button', { name: '删除旧版单列表' }))
  replaceHold()
  fireEvent.click(await screen.findByRole('button', { name: '确认删除规则' }))
  await screen.findByText(/已变化/)
  open()
  fireEvent.click(await screen.findByRole('button', { name: '删除旧版单列表' }))
  await screen.findByRole('button', { name: '确认删除规则' })
  act(() => {
    guest.dispatchEvent(new Event('did-navigate-in-page'))
  })
  expect(screen.queryByRole('button', { name: '确认删除规则' })).toBeNull()
  expect(screen.queryByText('旧版单列表')).toBeNull()
  expect(calls.map(c => c.action)).toEqual(['library', 'library'])
})

it('管理范围覆盖不同页面学过的全部栏目和旧版列表', async () => {
  setup(true, true)
  await screen.findByRole('button', { name: '停用帖子 · 评论与回复' })
  expect(screen.getAllByRole('button', { name: /^删除/ })).toHaveLength(13)
})

it('后台缺少管理能力时只给出升级提示', async () => {
  const { guest, calls } = setup(false)
  await screen.findByText(/当前后台还不支持独立管理栏目/)
  expect(calls).toHaveLength(0)
  expect(guest.executeJavaScript).not.toHaveBeenCalled()
})
