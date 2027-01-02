import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { type OutcomeReport, WritingOutcomes } from './writing-outcomes'

afterEach(cleanup)

const work = { kind: 'edit' as const, title: '采访记录', scene: '经验分享', included: true, adopted: false,
  verified: false, direction: '', parts: ['标题', '正文'], before: 43, after: 12 }

const report: OutcomeReport = { stamp: 'stamp', edits_only: true, declined: 0, items: [
  { ...work, key: 'recent', sampling: { title: 'counted', body: 'counted' } },
  { ...work, key: 'copy', sampling: { title: 'duplicate', body: 'duplicate' } },
  { ...work, key: 'older', title: '另一篇', sampling: { title: 'older', body: 'counted' } },
  { ...work, key: 'paused', title: '暂停的稿件', included: false, sampling: {} }
] }

it('distinguishes permission from counts and explains skipped parts without hiding controls', () => {
  const select = vi.fn()

  render(<WritingOutcomes disabled={false} report={report} select={select} />)
  fireEvent.click(screen.getByText('改稿记录 · 3 份允许参考'))
  expect(screen.getByText('普通改稿统计 · 标题 1 篇 · 正文 2 篇')).toBeTruthy()
  const [current, duplicate, older, paused] = screen.getAllByRole('listitem')

  expect(within(current).getByText('标题已计入 · 正文已计入')).toBeTruthy()
  expect(within(duplicate).getByText('标题改动重复，未另计 · 正文改动重复，未另计')).toBeTruthy()
  expect(within(older).getByText('标题不在最近 8 篇内 · 正文已计入')).toBeTruthy()
  expect(within(paused).queryByText(/已计入/)).toBeNull()
  fireEvent.click(within(duplicate).getByRole('button', { name: '暂停参考 · 采访记录' }))
  expect(select).toHaveBeenCalledExactlyOnceWith('copy', false)
})

it('shows only the allowed part and remains compatible with older reports without sampling information', () => {
  const view = render(<WritingOutcomes disabled={false}
    report={{ ...report, items: [{ ...work, key: 'part', sampling: { title: 'counted' } }] }} select={vi.fn()} />)

  fireEvent.click(screen.getByText('改稿记录 · 1 份允许参考'))
  expect(screen.getByText('普通改稿统计 · 标题 1 篇 · 正文 0 篇')).toBeTruthy()
  expect(screen.getByText('标题已计入')).toBeTruthy()
  expect(screen.queryByText(/正文已计入/)).toBeNull()
  view.rerender(<WritingOutcomes disabled={false} report={{ ...report, items: [{ ...work, key: 'old' }] }} select={vi.fn()} />)
  expect(screen.getByText('改稿记录 · 1 篇可参考')).toBeTruthy()
  expect(screen.queryByText(/普通改稿统计/)).toBeNull()
})
