import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { PhoneArticleLinks } from './phone-article-links'

const row = { id: 'share', name: '书库', phone: 2, sequence: 7, state: 'linked', source_id: 'edition',
  route: 'ja/post', received: '2026-12-20T04:00:00Z' }

const info = { account: 'account', epoch: 3, count: 1, supports_reuse: true }

const material = { id: 'share', source: 'edition', day: '2026-12-20', title: '手冲指南', topic: '咖啡',
  url: 'https://books.example/ja/post/public', excerpt: '按当天的水温调整浸泡时间。', review: '1'.repeat(64), selected: false }

afterEach(cleanup)

async function setup(lost = false, supported = true) {
  const refresh = vi.fn()
  let selected = false

  const rest = vi.fn(async (path: string, { body }: {body: { action: string }}) => {
    expect(path).toBe('/workspaces/phone-articles')

    if (body.action === 'list') {return { items: [row] }}

    if (body.action === 'pin_material') {
      selected = true

      if (lost) {throw new Error('连接中断')}
    }

    return { ...material, selected, review: (selected ? '2' : '1').repeat(64) }
  })

  const panel = (ctx: PluginContext) =>
    <PhoneArticleLinks ctx={ctx} info={{ ...info, supports_reuse: supported }} refresh={refresh} select={vi.fn()} />

  const view = render(panel({ rest } as unknown as PluginContext))
  fireEvent.click(screen.getByText('手机文章线索 · 1 条'))
  await screen.findByText('查看匹配资料')

  return { rest, refresh, switchOwner: () => view.rerender(panel({ rest: vi.fn(async () => ({ items: [] })) } as unknown as PluginContext)) }
}

it('confirms the edition associated with the original receipt, never routing by the displayed link', async () => {
  const { rest, refresh } = await setup()
  const check = screen.getByRole('button', { name: /核对长期复用.*手机 2 · 线索 7/ })
  fireEvent.click(check)
  const dialog = await screen.findByRole('dialog')
  await within(dialog).findByText('手冲指南')

  for (const word of [material.day, material.url, material.topic, material.excerpt, '手机 2 · 线索 7', '模型']) {
    expect(dialog.textContent).toContain(word)
  }

  expect(within(dialog).queryByRole('link')).toBeNull()
  fireEvent.click(within(dialog).getByRole('button', { name: '取消' }))
  expect(rest).toHaveBeenCalledTimes(2)
  fireEvent.click(check)
  fireEvent.click(await screen.findByRole('button', { name: '确认加入长期素材' }))
  await screen.findByText(/已加入长期素材/)
  expect(rest.mock.calls.at(-1)?.[1].body).toEqual({
    action: 'pin_material', account: 'account', epoch: 3, id: row.id, source: row.source_id, review: material.review
  })
  expect(JSON.stringify(rest.mock.calls)).not.toContain(material.url)
  fireEvent.click(screen.getByRole('button', { name: '完成' }))
  expect(refresh).toHaveBeenCalledOnce()
})

it('resolves a missing receipt by reading again, then discards the decision after changing owner', async () => {
  const { rest, switchOwner } = await setup(true)
  fireEvent.click(screen.getByRole('button', { name: /核对长期复用/ }))
  fireEvent.click(await screen.findByRole('button', { name: '确认加入长期素材' }))
  fireEvent.click(await screen.findByRole('button', { name: '重新核对复用状态' }))
  await screen.findByRole('button', { name: '确认取消长期复用' })
  expect(rest.mock.calls.map(([, options]) => options.body.action)).toEqual([
    'list', 'review_material', 'pin_material', 'review_material'
  ])
  switchOwner()
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(screen.queryByText(material.title)).toBeNull()
})

it('keeps old receipt lists usable without requesting a new action', async () => {
  const { rest } = await setup(false, false)
  expect(screen.queryByRole('button', { name: /核对长期复用/ })).toBeNull()
  expect(rest).toHaveBeenCalledOnce()
})
