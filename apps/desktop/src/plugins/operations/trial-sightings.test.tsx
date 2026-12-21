import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { AndroidTrial } from './android-trial'

afterEach(cleanup)

const first = 'https://book.example/post/one'
const second = 'https://book.example/post/two'

const draft = {
  id: 'trial:one', day: '2026-12-20', title: '读书日', platform: 'book.example', held: true,
  revision: 'a'.repeat(64), handoff: { version: 'review', today: '2026-12-21' }, can_clear: true,
  sightings: [{ url: first, shares: 2 }, { url: second, shares: 1 }]
}

async function open() {
  const send = vi.fn()

  const rest = vi.fn(async (path: string, _request: unknown) => {
    if (path.includes('/operator/trials/')) { throw new Error('lost') }

    return { items: [draft] }
  })

  render(<AndroidTrial account="slot" busy={false} ctx={{ rest } as unknown as PluginContext}
    epoch={3} send={send} topic="book" />)
  fireEvent.click(screen.getByText('交接试运营样稿'))
  await screen.findByText(/有 2 个同文网址/)
  fireEvent.click(screen.getByText('登记已发布作品'))

  return { send, rest }
}

it('requires explicit selection and renewed acknowledgement after choosing another matching public URL', async () => {
  const { send, rest } = await open()
  const url = screen.getByLabelText('公开作品链接') as HTMLInputElement
  expect(url.value).toBe('')
  expect(screen.getByText(first)).toBeTruthy()
  const options = screen.getAllByRole('button', { name: /填入网址/ })
  fireEvent.click(options[0])
  expect(url.value).toBe(first)
  expect(rest).toHaveBeenCalledTimes(1)
  fireEvent.change(screen.getByLabelText('发布账号标识'), { target: { value: 'bookshop' } })
  fireEvent.change(screen.getByLabelText('实际发布日期'), { target: { value: draft.day } })
  const check = screen.getByLabelText('已在平台核对账号、日期和作品') as HTMLInputElement
  fireEvent.click(check)
  fireEvent.click(options[1])
  expect(check.checked).toBe(false)
  expect(url.value).toBe(second)
  fireEvent.click(check)
  fireEvent.click(screen.getByRole('button', { name: '登记已人工发布' }))
  await waitFor(() => expect(rest).toHaveBeenCalledTimes(2))
  expect(rest.mock.calls[1][1]).toMatchObject({ body: { url: second, sighting_revision: draft.revision } })
  expect(rest.mock.calls[1][1]).not.toHaveProperty('body.handoff_version')
  expect((await screen.findByRole('alert')).textContent).toContain('刷新')
  expect(send).not.toHaveBeenCalled()
})

it('warns before clearing a handoff and keeps it on cancellation', async () => {
  const { rest, send } = await open()
  fireEvent.click(screen.getByText('核对未发并解除交接'))
  await screen.findByText(/请逐一核对同文网址/)
  fireEvent.click(screen.getByText('取消'))
  expect(rest).toHaveBeenCalledTimes(1)
  expect(send).not.toHaveBeenCalled()
})
