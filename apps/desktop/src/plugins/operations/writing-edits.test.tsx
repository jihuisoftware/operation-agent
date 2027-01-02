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

it('lets authors keep the title change but withhold a factual correction from learning', () => {
  const focus = vi.fn()
  const both: OutcomeReport = { ...report, items: [{ ...report.items[0], parts:['标题','正文'], focus:'all' }] }
  const props = { disabled:false, report:both, select:vi.fn(), focus }
  const view = render(<WritingOutcomes {...props} />)

  fireEvent.click(screen.getByText('改稿记录 · 1 篇可参考'))
  const options = screen.getByRole('combobox', { name:'改稿参考范围 · 走访记录' })
  fireEvent.keyDown(options, { key: 'ArrowDown' })
  fireEvent.click(screen.getByRole('option', { name:'只参考标题' }))
  expect(focus).toHaveBeenCalledExactlyOnceWith('note', 'title')
  expect(props.select).not.toHaveBeenCalled()
  const title: OutcomeReport = { ...both, items: [{ ...both.items[0], focus:'title', changes:['标题改为问句'] }] }
  view.rerender(<WritingOutcomes {...props} report={title} />)
  expect(screen.getByText(/正文改动不参与/)).toBeTruthy()
  expect(screen.getByText('可参考的变化 · 标题改为问句')).toBeTruthy()
  fireEvent.keyDown(options, { key: 'ArrowDown' })
  fireEvent.click(screen.getByRole('option', { name:'全部参考' }))
  expect(focus).toHaveBeenLastCalledWith('note', 'all')
  view.rerender(<WritingOutcomes {...props} disabled report={title} />)
  expect(options.hasAttribute('disabled')).toBe(true)
})

it.each(['lost', 'confirmed'])('clears the pending proposal on a %s withdrawal receipt', async receipt => {
  const both = { ...report, items: [{ ...report.items[0], parts:['标题','正文'], focus:'all' }] }
  const page = { active:true, platform:'zhihu', stamp:'settings', values:{ headline:'点明主题' }, outcomes:both }

  const rest = vi.fn().mockResolvedValueOnce(page)
    .mockResolvedValueOnce({ reason:'待核对', values:{ headline:'直接提问' }, basis:{} })

  if (receipt === 'lost') {rest.mockRejectedValueOnce(new Error('断线'))}
  else {rest.mockResolvedValueOnce({ ...page, outcomes:{ ...both, items:[{ ...both.items[0], focus:'title' }] } })}

  const ctx = { rest } as unknown as PluginContext
  const { result } = renderHook(() => useWritingPreferences(ctx, undefined, 'zhihu'))
  await waitFor(() => expect(result.current.data?.stamp).toBe('settings'))
  await act(async () => { await result.current.run('suggest') })
  expect(result.current.proposal?.reason).toBe('待核对')
  await act(async () => { await result.current.run('edit_focus', { sample:'note', focus:'title' }) })
  expect(rest.mock.calls[2][1].body).toEqual({ platform:'zhihu', action:'edit_focus', sample:'note',
    focus:'title', stamp:'settings', outcome_stamp:'shown' })
  expect(result.current.proposal).toBeUndefined()

  if (receipt === 'lost') {
    expect(result.current.error).toContain('改稿参考范围未确认')
    expect(result.current.notice).toBe('')
  } else {
    expect(result.current.notice).toContain('改稿参考范围')
    expect(result.current.data?.outcomes?.items[0].focus).toBe('title')
  }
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
