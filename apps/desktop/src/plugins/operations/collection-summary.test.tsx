import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

// The test supplies the locale registry normally owned by the desktop host.
// eslint-disable-next-line no-restricted-imports
import { registerPluginLocales } from '@/i18n/plugin-i18n'

import { CollectionSummary } from './collection-summary'
import { collectionSummaryZh } from './collection-summary-zh'

beforeEach(() => registerPluginLocales('operations', { zh: { collectionSummary: collectionSummaryZh } }))
afterEach(cleanup)

it('shows the reused plan separately from calls made in the current batch', () => {
  render(<CollectionSummary ctx={{} as PluginContext} data={{
    started: '2026-12-23T01:00:00Z', state: 'completed', limit: 5, succeeded: 1, new: 1, failed: 0, already_read: 0,
    retried: 0, not_attempted: 120, duplicate_content: 0, search_errors: 0, agent: true,
    plan: '核对冬促价格', plan_reused: true, agent_calls: 0, agent_call_limit: 2, agent_rounds: 0, evaluated: 0, qualified: 2
  }} />)
  expect(screen.getByText(/复用采集计划 · 核对冬促价格/)).toBeTruthy()
  expect(screen.getByText(/本批调用模型 0 次.*可读取 2 条/)).toBeTruthy()
  expect(screen.getByText(/本批模型请求上限 2 次/)).toBeTruthy()
  expect(screen.getByText(/初筛达到 70 分/)).toBeTruthy()
})

it('distinguishes submitted, scored and eligible candidates using the recorded threshold', () => {
  render(<CollectionSummary ctx={{} as PluginContext} data={{
    started: '2026-12-23T01:00:00Z', state: 'completed', limit: 100, succeeded: 1, new: 1, failed: 0, already_read: 0,
    retried: 0, not_attempted: 29, duplicate_content: 0, search_errors: 0, agent: true,
    evaluated: 30, scored: 12, qualified: 6, min_score: 55, changed_candidates: 2
  }} />)
  expect(screen.getByText(/2 条候选已变化/)).toBeTruthy()
  expect(screen.getByText(/提交评估 30 条.*已评分 12 条.*可读取 6 条/)).toBeTruthy()
  expect(screen.getByText(/初筛达到 55 分/)).toBeTruthy()
})

it('shows the observed English query and fetches seven-day outcomes only on demand', async () => {
  const rest = vi.fn().mockResolvedValue({ start: '2026-11-01', end: '2026-11-07', keywords: ['工具调用'],
    relevant: 4, relevant_per_100: 40, new_per_100: 50, attempted: 10, organization_calls: 1, fixed_not_read_today: 0,
    cited_english: 2, cited_unknown_language: 0, legacy_batches: 0 })

  render(<CollectionSummary ctx={{ rest } as unknown as PluginContext} data={{
    started: '2026-11-07T01:00:00Z', state: 'completed', limit: 100, succeeded: 9, new: 5, failed: 1, already_read: 0,
    retried: 0, not_attempted: 0, duplicate_content: 4, search_errors: 0, english_reason: '需要官方资料',
    queries: [{ query: 'tool calling evaluation', keyword: '工具调用', language: 'en' }]
  }} />)
  expect(screen.getByText(/英文 · 工具调用 → tool calling evaluation/)).toBeTruthy()
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '查看近七日采集成效' }))
  expect(await screen.findByText(/选题引用英文原文 2 条/)).toBeTruthy()
  expect(rest).toHaveBeenCalledWith('/sources/collection-report')
})
