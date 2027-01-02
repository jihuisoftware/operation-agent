import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ExperienceEntry } from './experience-entry'

afterEach(cleanup)

it('keeps the original platform evidence visible without offering a daily comparison or re-adoption', () => {
  const rest = vi.fn()
  const change = vi.fn()

  const row = {
    id: 'review', topic_id: 'topic', platform: '论坛', revision: 3, created: '2026-12-10T08:00:00Z',
    category: '平台特点', statement: '标题先用问题引出复盘', status: 'adopted', assets: [],
    metric_change: '试运营指标已更新，原判断已停用', unverified_metric: true,
    evidence: [{ day: '2026-12-08', account_id: '门店', name: '咨询', value: 0, unit: '人',
      definition: '按人去重', window_hours: 24 }]
  }

  render(<ExperienceEntry change={change} ctx={{ rest } as unknown as PluginContext} row={row} />)
  expect(screen.getByText(/原决定为/)).toBeTruthy()
  expect(screen.getByText(/素材库 → 平台研究/)).toBeTruthy()
  expect(screen.queryByText('核对最新读数')).toBeNull()
  expect(screen.queryByText('以后都这样')).toBeNull()
  fireEvent.click(screen.getByText('依据与结果'))
  expect(screen.getByText(/原依据 · 2026-12-08 · 门店 · 咨询 0人 · 按人去重 · 观察 24 小时/)).toBeTruthy()
  expect(change).not.toHaveBeenCalled()
  expect(rest).not.toHaveBeenCalled()
})
