import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { Api, Guest } from '../types'

import { DraftLesson } from './draft-lesson'
import { NotificationLesson } from './notification-lesson'
import { digest } from './surface'

afterEach(cleanup)

const site = 'manual-' + 'f'.repeat(32)
const token = 'e'.repeat(64)

function setup(draft: boolean, ready = false) {
  const calls: Record<string, unknown>[] = []
  const channel = draft ? 'draft' : 'articles:replies'
  let actor = 'ordinary-operator'
  let loseReceipt = false
  let restored = false

  const guest = Object.assign(render(<div />).container, {
    getURL: () => 'https://desk.example/',
    executeJavaScript: vi.fn(async () => ({ actor, documentTime: 18 }))
  }) as unknown as Guest

  const api = (async (path: string, body: Record<string, unknown>) => {
    if (path === '/policy') { return { version: 4 } }

    if (path === '/worker/web-check') {
      return { generation: 3, draft_lesson: 1, draft_library: 1, notification_lesson: 1, notification_library: 1,
        notification_sections: 1, lesson_versions: 1 }
    }

    calls.push(body)

    if (body.action === 'restore_draft' || body.action === 'restore_list') {
      restored = true

      if (loseReceipt) { throw new Error('未收到结果') }
    }

    const versions = [
      { version: 2, verified_at: '2026-12-25T08:00:00Z', changes: ['route'], restore: 'a'.repeat(64) },
      { version: 1, verified_at: null, changes: [draft ? 'title' : 'marker'], restore: token }
    ]

    return {
      issued: Math.floor(Date.now() / 1000),
      items: [{ channel, version: restored ? 5 : 4, blocked: false, passes: restored && !ready ? 0 : 2,
        previous: true, pause: 'pause', erase: 'erase', versions }]
    }
  }) as Api

  const Component = draft ? DraftLesson : NotificationLesson
  render(<Component acquire={vi.fn(async () => true)} api={api} back={vi.fn()} guest={guest}
    home="https://desk.example/" release={vi.fn()} site={site} worker="desk" />)
  const open = () => fireEvent.click(screen.getByText(draft ? '接管并管理草稿规则' : '接管并管理栏目'))

  async function select() {
    open()
    fireEvent.click(await screen.findByText(/已验证的历史版式/))
    const control = await screen.findByRole('button', { name: draft ? '回退草稿字段到版本 1' : '回退文章 · 收到的回复到版本 1' })
    fireEvent.click(control)

    return screen.findByRole('button', { name: '确认回退规则' })
  }

  return { open, calls, select, channel, changeActor: () => { actor = 'different' }, lose: () => { loseReceipt = true } }
}

it.each([true, false])('restores only the chosen version with a fresh confirmation and no lesson text (draft %s)', async draft => {
  const { calls, channel, select } = setup(draft)
  const button = await select()
  expect(screen.getByText(/把版本 1 保存为版本 5/)).toBeTruthy()
  expect(calls.map(row => row.action)).toEqual(['library'])
  fireEvent.click(button)
  expect(await screen.findByText(/回退为新版本 5/)).toBeTruthy()
  expect(calls.map(row => row.action)).toEqual(['library', draft ? 'restore_draft' : 'restore_list'])
  const document = await digest([site, await digest('ordinary-operator'), 18])
  expect(calls[0].document).toBe(document)
  expect(calls[1]).toMatchObject({ target_version: 1, channel, review: token, document })
  expect(JSON.stringify(calls)).not.toMatch(/ordinary-operator|desk\.example|rule|title|marker|rows|path_digest/)
})

it('refuses an account switch between version selection and confirmation', async () => {
  const { calls, changeActor, select } = setup(true)
  const button = await select()
  changeActor()
  fireEvent.click(button)
  expect((await screen.findByRole('alert')).textContent).toContain('已变化')
  expect(calls.map(row => row.action)).toEqual(['library'])
})

it('requires rereading after a lost response, with no automatic retry', async () => {
  const { calls, lose, select, open } = setup(false)
  const button = await select()
  lose()
  fireEvent.click(button)
  await screen.findByText(/变更结果未确认/)
  open()
  await screen.findByText(/版本 5 · 已验证 0\/2 次/)
  expect(calls.map(row => row.action)).toEqual(['library', 'restore_list', 'library'])
})

it('never accepts a restore result that carries old verification passes', async () => {
  const { calls, select } = setup(true, true)
  fireEvent.click(await select())
  await screen.findByText(/变更结果未确认/)
  expect(calls.map(row => row.action)).toEqual(['library', 'restore_draft'])
})
