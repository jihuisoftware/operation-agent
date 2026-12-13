import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { createPluginContext, type HermesPlugin } from '@/contrib/plugin'
import { CoverDesignerPanels, type CoverDesignerProps, type CoverJob } from './cover-designer'

const [designer] = Object.values(
  import.meta.glob<HermesPlugin>('../plugins/cover-designer/plugin.js', { eager: true, import: 'default' })
)
const disposers: Array<() => void> = []

afterEach(() => {
  cleanup()
  for (const dispose of disposers.splice(0)) dispose()
})

it('shows the actual selected round, its four scores and advice, and keeps blocked images unavailable', async () => {
  designer.register(createPluginContext(designer.id, dispose => disposers.push(dispose)))
  const job: CoverJob = {
    id: 'preview',
    revision: 1,
    state: 'completed',
    asset_id: 'original',
    selected_round: 1,
    selection_reason: '优化版被拦截，保留此前合格的封面',
    rounds: [
      {
        asset_id: 'original',
        design: { template: 'spotlight' },
        reason: '突出标题',
        review: {
          pass: true,
          reason: '清晰',
          issues: [],
          suggestions: ['留白可稍少'],
          score: 86,
          scores: { readability: 90, layout: 80, relevance: 86, consistency: 88 }
        }
      },
      {
        asset_id: 'blocked',
        design: { template: 'editorial' },
        reason: '调整字号',
        review: {
          pass: false,
          blocked: true,
          reason: '文字不完整',
          issues: ['标题被裁切']
        }
      }
    ]
  }
  const panel: CoverDesignerProps = {
    title: '评估指南',
    latest: async () => job,
    detail: vi.fn(),
    start: vi.fn(),
    apply: vi.fn(),
    image: id => <span>{id}</span>
  }
  render(<CoverDesignerPanels panel={panel} />)
  expect(await screen.findByText(/已选第 1 轮/)).toBeTruthy()
  const [winner, blocked] = screen.getAllByRole('article', { hidden: true })
  expect(within(winner).getByText(/86 分 · 已选用/)).toBeTruthy()
  expect(within(winner).getByText(/可读性 90 · 布局 80/)).toBeTruthy()
  expect(within(winner).getByText('审美建议 · 留白可稍少')).toBeTruthy()
  expect(within(blocked).getByText('问题 · 标题被裁切')).toBeTruthy()
  expect(within(blocked).queryByText('人工选用这一版')).toBeNull()
  expect(panel.apply).not.toHaveBeenCalled()
})
