import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { useWritingPreferences } from './use-writing-preferences'
import { type OutcomeReport, WritingOutcomes } from './writing-outcomes'

afterEach(cleanup)

const report: OutcomeReport = {
  stamp: 'shown', declined: 0, edits_only: true, items: [
    { key: 'note', kind: 'edit', title: '走访记录', included: true, parts: ['正文'], before: 36, after: 10,
      scene: '经验分享', adopted: false, verified: false, direction: '' }
  ]
}

it('shows the net edit and lets the author withdraw it without claiming a review or publication', () => {
  const select = vi.fn()
  const view = render(<WritingOutcomes disabled={false} report={report} select={select} />)

  fireEvent.click(screen.getByText('改稿记录 · 1 篇可参考'))
  expect(screen.getByText('正文 36 → 10 字')).toBeTruthy()
  expect(screen.queryByText(/尚未采用|已核实发布|人工审核采用/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '暂停参考 · 走访记录' }))
  expect(select).toHaveBeenCalledWith('note', false)

  const paused = { ...report, items: report.items.map(item => ({ ...item, included: false })) }
  view.rerender(<WritingOutcomes disabled={false} report={paused} select={select} />)
  fireEvent.click(screen.getByRole('button', { name: '恢复参考 · 走访记录' }))
  expect(select).toHaveBeenLastCalledWith('note', true)
})

it.each([report, undefined])('binds both suggestion and acceptance to the visible evidence, even when absent', async outcomes => {
  const page = { active: true, platform: 'zhihu', stamp: 'settings', values: { headline: '点明主题' }, outcomes }

  const rest = vi.fn().mockResolvedValueOnce(page)
    .mockResolvedValueOnce({ reason: '合成建议', values: { headline: '直接提问' }, basis: {} })
    .mockResolvedValueOnce(page)

  const ctx = { rest } as unknown as PluginContext
  const { result } = renderHook(() => useWritingPreferences(ctx, undefined, 'zhihu'))

  await waitFor(() => expect(result.current.data?.stamp).toBe('settings'))
  await act(async () => { await result.current.run('suggest') })
  await act(async () => { result.current.edit({ ...result.current.values!, headline: '直接提问' }, true) })
  await act(async () => { await result.current.run('save') })

  expect(rest.mock.calls[1][1].body).toMatchObject({ platform: 'zhihu', outcome_stamp: outcomes?.stamp ?? null })
  expect(rest.mock.calls[2][1].body).toMatchObject({ action: 'save', recommended: true, outcome_stamp: outcomes?.stamp ?? null })
})
