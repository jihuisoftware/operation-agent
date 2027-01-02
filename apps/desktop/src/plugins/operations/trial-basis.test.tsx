import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { type TrialDraft, TrialRecord } from './trial-record'

afterEach(cleanup)

const draft: TrialDraft = {
  id: 'd', topic_id: 't', platform: 'douyin', title: '现场记录', body: '采访前先征得受访者同意。',
  account: '人工发布', revision: 0, day: '2027-01-02', trial_started: '2027-01-02'
}

const changed = {
  state: 'changed' as const, sources: { total: 3, changed: 1 }, experience: { total: 1, changed: 1 },
  trials: { total: 0, changed: 0 }
}

it('flags changed material while collapsed and preserves manual reporting without automatically submitting', () => {
  const change = vi.fn()
  const view = render(<TrialRecord change={change} row={{ ...draft, basis:changed }} />)
  const summary = screen.getByText(/现场记录/)
  expect(summary.textContent).toContain('依据需复核')
  fireEvent.click(summary)
  const evidence = within(screen.getByRole('region', { name: '写稿依据' }))
  expect(evidence.getByText(/平台资料 3 条，1 条需复核/)).toBeTruthy()
  expect(evidence.getByText(/运营经验 1 条，1 条需复核/)).toBeTruthy()
  expect(evidence.queryByText(/跨期试验/)).toBeNull()
  expect(evidence.getByText(/已发布.*不要重复发布/)).toBeTruthy()
  expect(screen.getByRole('button', { name:'登记已人工发布' })).toBeTruthy()
  expect(change).not.toHaveBeenCalled()

  view.rerender(<TrialRecord change={change} row={{ ...draft, basis:changed, publication_url:'https://example.org/post/1',
    publication_account:'demo-author', revision:1, inactive_trial:true,
    measurements:[{ id:'a', day:'2027-01-02', name:'咨询', value:4, unit:'人', definition:'按人去重' }] }} />)
  expect(screen.getByText(/已有发布登记/)).toBeTruthy()
  expect(screen.getByText('https://example.org/post/1')).toBeTruthy()
  expect(screen.getByText(/咨询 4人/)).toBeTruthy()
  expect(screen.queryByRole('button', { name:'登记已人工发布' })).toBeNull()
  expect(change).not.toHaveBeenCalled()
})

it('shows a verified comparison without granting publication permission', () => {
  const basis = { ...changed, state:'unchanged' as const, sources:{ total:1, changed:0 },
    experience:{ total:0, changed:0 }, trials:{ total:2, changed:0 } }

  render(<TrialRecord change={vi.fn()} row={{ ...draft, basis }} />)
  fireEvent.click(screen.getByText(/现场记录/))
  const evidence = within(screen.getByRole('region', { name:'写稿依据' }))
  expect(evidence.getByText(/跨期试验 2 条/)).toBeTruthy()
  expect(evidence.getByText(/不代表.*发布许可/)).toBeTruthy()
  expect(evidence.queryByRole('button')).toBeNull()
})

it.each([
  ['unrecorded', /未留存/], ['mismatch', /无法匹配/], ['empty', /没有可追踪/]
] as const)('distinguishes %s from verified references', (state, message) => {
  render(<TrialRecord change={vi.fn()} row={{ ...draft, basis:{ state } }} />)
  fireEvent.click(screen.getByText(/现场记录/))
  expect(screen.getByRole('region', { name:'写稿依据' }).textContent).toMatch(message)
  expect(screen.queryByText(/依据版本未变化/)).toBeNull()
})

it('keeps a record from a previous backend readable without asserting evidence availability', () => {
  render(<TrialRecord change={vi.fn()} row={draft} />)
  fireEvent.click(screen.getByText(/现场记录/))
  expect(screen.getByText(draft.body)).toBeTruthy()
  expect(screen.queryByRole('region', { name:'写稿依据' })).toBeNull()
})
