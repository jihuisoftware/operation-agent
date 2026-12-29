import { type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { SourceLibrary } from './source-library'

afterEach(cleanup)
function setup() {
  const rows = [
    {
      id: 'one',
      title: '咖啡',
      day: '2026-01-03',
      state: 'read',
      url: 'https://example.org/a',
      cleanup_reason: '重复采集'
    },
    { id: 'two', title: '面包', day: '2026-01-05', state: 'read', url: 'https://example.org/b' }
  ]
  let blocked = false
  let deleted = false
  const calls: Record<string, unknown>[] = []
  const rest = vi.fn(async (path: string, opts?: { body?: Record<string, unknown> }) => {
    if (path === '/sources/unblock') {
      blocked = false
      return { ok: true }
    }
    if (path.startsWith('/sources?'))
      return {
        items: deleted ? rows.slice(1) : rows,
        page: 1,
        total_pages: 1,
        topic: '门店',
        selected_count: 0,
        total: 2,
        blocked: blocked ? ['https://example.org/a'] : []
      }
    if (path !== '/workspaces/trash') return {}
    const body = opts!.body!
    if (body.action === 'preview')
      return {
        name: '咖啡',
        ticket: body.block ? 'no-read' : 'ordinary',
        counts: { urls: 1, materials: 1, references: 1 }
      }
    calls.push(body)
    deleted = body.action === 'delete'
    blocked = !!body.block
    return { id: 'recycled' }
  })
  render(<SourceLibrary ctx={{ rest } as unknown as PluginContext} />)
  return calls
}

it('shows the affected references and only opts out by explicit selection', async () => {
  const calls = setup()
  const icon = await screen.findByRole('button', { name: '删除来源：咖啡' })
  expect(icon.textContent).toBe('')
  fireEvent.click(icon)
  await screen.findByText(/有 1 篇稿件引用.*仍可编辑、审核和发布/)
  const choice = screen.getByRole('checkbox', { name: /删除并不再采集/ }) as HTMLInputElement
  expect(choice.checked).toBe(false)
  fireEvent.click(choice)
  await waitFor(() => expect(choice.checked).toBe(true))
  expect(screen.queryByText(/仍可编辑、审核和发布/)).toBeNull()
  fireEvent.click(screen.getByText('确认删除'))
  await screen.findByText(/不再采集的链接/)
  expect(calls).toEqual([expect.objectContaining({ ids: ['one'], block: true, ticket: 'no-read' })])
  fireEvent.click(screen.getByText('允许再采集'))
  await waitFor(() => expect(screen.queryByText(/不再采集的链接/)).toBeNull())
})

it('suggests without deleting and uses a date cutoff for current page selection', async () => {
  const calls = setup()
  fireEvent.click(await screen.findByText(/选中建议清理项/))
  expect(calls).toHaveLength(0)
  fireEvent.change(screen.getByLabelText('选择截止日期'), { target: { value: '2026-01-04' } })
  fireEvent.click(screen.getByText(/选中本页符合日期/))
  fireEvent.click(screen.getByRole('button', { name: '删除所选来源（1）' }))
  fireEvent.click(await screen.findByText('确认删除'))
  fireEvent.click(await screen.findByText('撤销删除'))
  expect(calls[0]).toMatchObject({ ids: ['one'], ticket: 'ordinary', block: false })
  expect(calls[1]).toMatchObject({ action: 'restore', id: 'recycled' })
})
