import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ContentLibrary } from './content-library'
import { ActionManager } from './management'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

it('回执变化时清空旧核对结论，并将新证据与对应记录一起提交', async () => {
  const rest = vi.fn(async (path: string) => path.endsWith('/detail')
    ? { issue: {}, tracking: {}, manual_history: [] } : { steps: [] })

  const ctx = { rest } as unknown as PluginContext
  const row = { id: 'post', kind: 'comment', state: 'unknown', result: '{}', action_revision: 'A' }
  const panel = (revision: string) => <ActionManager ctx={ctx} onError={vi.fn()} refresh={async () => {}} rows={[{ ...row, action_revision: revision }]} />
  const view = render(panel('A'))

  fireEvent.click(screen.getByText('补充人工核对记录'))
  fireEvent.change(screen.getByLabelText('核对证据'), { target: { value: '旧说明' } })
  view.rerender(panel('B'))
  expect(screen.queryByDisplayValue('旧说明')).toBeNull()
  fireEvent.click(screen.getByText('补充人工核对记录'))
  fireEvent.change(screen.getByLabelText('核对证据'), { target: { value: '核对最新结果' } })
  fireEvent.click(screen.getByRole('button', { name: '保存人工核对' }))

  await waitFor(() => expect(rest).toHaveBeenCalledWith('/actions/post/resolve', {
    method: 'POST',
    body: { state: 'confirmed_not_published', evidence: '核对最新结果', action_revision: 'B' }
  }))
})

it.each([true, false])('先确认再发布须使用人工结论返回的新版本，收到版本 %s', async hasRevision => {
  vi.spyOn(window, 'confirm').mockReturnValue(true)

  const action = {
    id: 'one', publication_state: 'cancelled', title: '原稿', can_retry: false,
    action_revision: 'before', created: '2026-11-05T13:13:00Z', asset_ids: []
  }

  const rest = vi.fn(async (path: string) => {
    if (path.startsWith('/library/')) { return { compact: true, actions: [action], counts: { published: 1 } } }

    if (path.endsWith('/resolve')) { return { result: hasRevision ? { action_revision: 'after' } : {} } }

    return {}
  })

  render(<ContentLibrary ctx={{ rest } as unknown as PluginContext} initialStatus="failed" tab="published" />)
  fireEvent.click(await screen.findByRole('button', { name: '重新发布' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/actions/one/resolve',
    expect.objectContaining({ body: expect.objectContaining({ action_revision: 'before' }) })))

  if (hasRevision) {
    await waitFor(() => expect(rest).toHaveBeenCalledWith('/actions/one/retry',
      expect.objectContaining({ body: { action_revision: 'after' } })))
  } else {
    expect(await screen.findByText(/未取得最新核对版本/)).toBeTruthy()
    expect(rest.mock.calls.some(([path]) => path.endsWith('/retry'))).toBe(false)
  }
})
