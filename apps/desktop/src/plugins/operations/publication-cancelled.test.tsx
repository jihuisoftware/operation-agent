import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { ActionManager } from './management'

afterEach(cleanup)
it('lets an operator reconcile a cancelled publication without implicitly retrying it', async () => {
  const rest = vi.fn(async (path: string) => path.endsWith('/detail') ? { issue: { kind: 'pending', title: '提交结果需核对', help: '核对后填写证据' }, tracking: {}, snapshot: null, manual_history: [] } : { steps: [] })
  const refresh = vi.fn(async () => {})
  render(<ActionManager ctx={{ rest } as unknown as PluginContext} rows={[{ id: 'old', kind: 'publish', state: 'cancelled', version: 1, day: '2026-11-09', result: '{}' }]} refresh={refresh} onError={vi.fn()} />)
  fireEvent.click(screen.getByText('补充人工核对记录'))
  fireEvent.change(screen.getByLabelText('核对证据'), { target: { value: '人工检查平台确认未发布' } })
  fireEvent.click(screen.getByRole('button', { name: '保存人工核对' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/actions/old/resolve', { method: 'POST', body: { state: 'confirmed_not_published', evidence: '人工检查平台确认未发布' } }))
  expect(rest.mock.calls.some(([path]) => path.endsWith('/retry'))).toBe(false)
  expect(refresh).toHaveBeenCalledOnce()
})

it.each([
  ['确认发布成功', 'published'],
  ['确认发布失败', 'confirmed_not_published']
])('saves %s as an operator decision without requiring a separate note', async (label, state) => {
  const rest = vi.fn(async (path: string) => path.endsWith('/detail')
    ? { issue: {}, tracking: {}, manual_history: [] } : { steps: [] })
  const refresh = vi.fn(async () => {})
  render(<ActionManager ctx={{ rest } as unknown as PluginContext} rows={[{
    id: 'action', kind: 'publish', state: 'unknown', version: 1, day: '2026-12-04', result: '{}'
  }]} refresh={refresh} onError={vi.fn()} />)
  fireEvent.click(screen.getByText('补充人工核对记录'))
  expect(screen.getAllByRole('option').map(option => option.textContent)).toEqual(['确认发布成功', '确认发布失败'])
  fireEvent.change(screen.getByRole('combobox', { name: '人工核对结果' }), { target: { value: state } })
  fireEvent.click(screen.getByRole('button', { name: '保存人工核对' }))
  await waitFor(() => expect(refresh).toHaveBeenCalledOnce())
  expect(rest).toHaveBeenCalledWith('/actions/action/resolve', { method: 'POST', body: { state, evidence: '人工核对：' + label } })
  expect(rest.mock.calls.some(([path]) => path.endsWith('/retry'))).toBe(false)
})

it.each([
  ['confirmed_not_published', false],
  ['unknown', true]
])('uses the same single retry control in the detail toolbar for %s', async (state, canRetry) => {
  const rest = vi.fn(async (path: string) => path.endsWith('/detail') ? {
    state, can_retry: canRetry, issue: {}, tracking: {}, manual_history: []
  } : { steps: [] })
  render(<ActionManager ctx={{ rest } as unknown as PluginContext} rows={[{
    id: 'post', kind: 'publish', state, result: '{}'
  }]} refresh={async () => {}} onError={vi.fn()} />)
  const check = await screen.findByRole('button', { name: '立即核对（不重发）' })
  const retry = screen.getByRole('button', { name: '重新发布' })
  expect(retry.parentElement).toBe(check.parentElement)
  fireEvent.click(retry)
  await waitFor(() => expect(rest.mock.calls.filter(([path]) => path === '/actions/post/retry')).toHaveLength(1))
})
