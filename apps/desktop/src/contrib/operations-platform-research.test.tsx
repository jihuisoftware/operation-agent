import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeAll, expect, it, vi } from 'vitest'

import { OperatorPage } from '@/plugins/operations/operator-page'
import { type Candidate, PlatformCandidates } from '@/plugins/operations/platform-candidates'

import { discoverBundledPlugins } from './plugins'

vi.mock('./runtime-loader', () => ({ watchRuntimePlugins: vi.fn() }))
beforeAll(async () => {
  await discoverBundledPlugins()
})
afterEach(cleanup)

const candidate: Candidate = {
  id: 'p',
  revision: 3,
  name: '抖音',
  platform: 'douyin',
  status: 'candidate',
  researched: '2026-12-15',
  audience: '萌宠观众',
  effort: '复用现有素材',
  metric: '评论咨询',
  reason: '有同类短视频样本',
  url: 'https://example.org/1',
  source_url: 'https://example.org/1',
  trial_task: '待trial_subjects确认后再试发',
  capabilities: ['研究', '拟稿'],
  findings: [
    { type: '实际内容', text: '有洗澡攻略', day: '2026-12-14', url: 'https://example.org/2' },
    { type: '实际内容', text: '有宠物日常', day: '2026-12-15', url: 'https://example.org/3' }
  ],
  unknowns: ['账号转化率']
}

it('keeps cumulative evidence and source access behind the summary even in read-only mode', () => {
  const change = vi.fn()
  const legacy = { ...candidate, metric: '有效讨论数、咨询数（口径待analytics定义）' }
  render(<PlatformCandidates candidates={[legacy]} change={change} disabled />)
  expect(screen.getByRole('region', { name: '研究摘录' }).textContent).toContain('有洗澡攻略')
  expect(screen.getByText('暂未生成总结')).toBeTruthy()
  expect(screen.getByText('有效讨论数、咨询数（统计方式待确认）')).toBeTruthy()
  expect(screen.queryByText('待试运营内容确认后再试发')).toBeNull()
  expect(screen.queryByText('有宠物日常')).toBeNull()
  expect(screen.queryByText('账号转化率')).toBeNull()
  expect(screen.queryByText(candidate.url)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: /研究发现.*2/ }))
  expect(screen.getAllByText('实际内容')).toHaveLength(1)
  expect(within(screen.getByRole('list')).getByText('有洗澡攻略')).toBeTruthy()
  expect(screen.getByText('2026-12-14')).toBeTruthy()
  expect(screen.getByText('https://example.org/2')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: /待核实.*1/ }))
  expect(screen.getByText('账号转化率')).toBeTruthy()
  expect(screen.queryByText('有宠物日常')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '更多信息' }))
  expect(screen.getByText('待试运营内容确认后再试发')).toBeTruthy()
  expect(screen.getAllByText(candidate.url)).toHaveLength(1)
  expect(screen.getByRole('button', { name: '同意入驻' }).matches(':disabled')).toBe(true)
  expect(change).not.toHaveBeenCalled()
})

it('keeps research and enrollment scoped to the selected platform and preserves the queued state', async () => {
  const rest = vi.fn().mockResolvedValue({
    active: true,
    epoch: 7,
    tasks: [],
    drafts: [],
    reports: [],
    stops: [],
    experiences: [],
    candidates: [candidate, { ...candidate, name: '知乎', platform: 'zhihu', id: 'zh', research_requested: true }]
  })

  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} tab="platforms" />)
  const row = within(await screen.findByRole('article', { name: '抖音' }))
  expect(screen.getByRole('button', { name: '等待行业研读' }).matches(':disabled')).toBe(true)
  expect(screen.queryByLabelText('查看运营日期')).toBeNull()
  fireEvent.click(row.getByRole('button', { name: '继续研究' }))
  expect(rest).toHaveBeenCalledWith('/operator/platforms/p', {
    method: 'POST',
    body: expect.objectContaining({ action: 'research', revision: 3, epoch: 7 })
  })
  await waitFor(() => expect(row.getByRole('button', { name: '同意入驻' }).matches(':disabled')).toBe(false))
  fireEvent.click(row.getByRole('button', { name: '同意入驻' }))
  expect(rest).toHaveBeenCalledWith('/operator/platforms/p', {
    method: 'POST',
    body: expect.objectContaining({ action: 'enroll', revision: 3, epoch: 7 })
  })
  await waitFor(() => expect(row.getByRole('button', { name: '继续研究' }).matches(':disabled')).toBe(false))
})

it('shows three findings at a time and switches categories without invoking a research action', () => {
  const findings = Array.from({ length: 4 }, (_, index) => ({
    type: '实际内容',
    text: '参考作品' + index,
    day: '2026-12-14',
    url: 'https://example.org/' + index
  }))

  findings.push({ type: '用户体验', text: '观众反馈', day: '2026-12-15', url: 'https://example.org/5' })
  const change = vi.fn()
  render(<PlatformCandidates candidates={[{ ...candidate, findings }]} change={change} />)
  fireEvent.click(screen.getByRole('button', { name: /研究发现.*5/ }))
  expect(within(screen.getByRole('list')).getAllByText(/参考作品/)).toHaveLength(3)
  fireEvent.click(screen.getByRole('button', { name: '查看其余 1 条' }))
  expect(screen.getByText('参考作品3')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: /用户体验/ }))
  expect(screen.getByText('观众反馈')).toBeTruthy()
  expect(within(screen.getByRole('list')).queryByText(/参考作品/)).toBeNull()
  expect(change).not.toHaveBeenCalled()
})

it('filters trial drafts by day while keeping research cumulative and historical actions read-only', async () => {
  const data = { active: true, epoch: 7, tasks: [], reports: [], stops: [], experiences: [], candidates: [candidate] }

  const draft = {
    id: '稿件',
    revision: 3,
    topic_id: 't',
    title: '第一篇样稿',
    body: '正文',
    day: '2026-12-15',
    platform: '抖音'
  }

  const rest = vi.fn(async (path: string) => ({ ...data, drafts: path.includes('?day=') ? [] : [draft] }))
  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} tab="platforms" />)
  fireEvent.change(await screen.findByLabelText('样稿日期'), { target: { value: '2026-12-14' } })
  expect(await screen.findByText('当天没有试运营样稿。')).toBeTruthy()
  expect(screen.getByRole('article', { name: '抖音' })).toBeTruthy()
  expect(screen.getByRole('button', { name: '同意入驻' }).matches(':disabled')).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: '全部日期' }))
  expect(await screen.findByText(/第一篇样稿/)).toBeTruthy()
  expect(screen.getByRole('button', { name: '同意入驻' }).matches(':disabled')).toBe(false)
})

it('clears stale observations on refresh and only requests new research after a click', () => {
  const change = vi.fn()
  const view = render(<PlatformCandidates candidates={[candidate]} change={change} />)
  fireEvent.click(screen.getByRole('button', { name: /研究发现.*2/ }))
  expect(screen.getByText('有宠物日常')).toBeTruthy()

  const stale: Candidate = { ...candidate, reason: '', source_url: '', research_stale: true,
    discovery_stale: true, findings: [], unknowns: [] }

  view.rerender(<PlatformCandidates candidates={[stale]} change={change} />)
  expect(screen.queryByText('有宠物日常')).toBeNull()
  expect(screen.queryByRole('button', { name: /研究发现/ })).toBeNull()
  expect(screen.getByText(/资料已变化或撤回/)).toBeTruthy()
  expect(change).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '继续研究' }))
  expect(change).toHaveBeenCalledExactlyOnceWith(stale, 'research')

  const refreshed = { ...stale, summary: '重新访谈后有了新的观察。', research_stale: false }
  view.rerender(<PlatformCandidates candidates={[refreshed]} change={change} />)
  expect(screen.queryByText(/资料已变化或撤回/)).toBeNull()
  expect(screen.getByText(refreshed.summary)).toBeTruthy()
})

it('shows the current summary for each platform without losing the trial decision or review date', () => {
  const row = {
    ...candidate,
    summary: '抖音有不少喂食短视频。先拍一条换草演示，看看有没有人提问。',
    summary_updated: '2026-12-12',
    summary_reviewed: '2026-12-14',
    summary_urls: ['https://example.org/2'],
    conclusion: '本周还没有足够的互动数据。'
  }

  const change = vi.fn()
  const { rerender } = render(<PlatformCandidates candidates={[row]} change={change} />)
  expect(screen.getByRole('region', { name: '平台总结' }).textContent).toContain(row.summary)
  expect(screen.queryByText(row.conclusion)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '更多信息' }))
  expect(screen.getByText(row.conclusion)).toBeTruthy()
  expect(screen.getByText('待试运营内容确认后再试发')).toBeTruthy()
  expect(screen.getByText(row.summary_reviewed)).toBeTruthy()
  expect(screen.getByText(row.summary_updated)).toBeTruthy()
  expect(screen.getByText('https://example.org/2')).toBeTruthy()
  const next = { ...row, summary: '换草演示有了新反馈，下一条可以回答具体问题。' }
  rerender(
    <PlatformCandidates
      candidates={[next, { ...row, name: '知乎', id: 'zh', summary: '适合写问答。' }]}
      change={change}
    />
  )
  expect(within(screen.getByRole('article', { name: '抖音' })).getByText(next.summary)).toBeTruthy()
  expect(within(screen.getByRole('article', { name: '知乎' })).getByText('适合写问答。')).toBeTruthy()
  expect(screen.queryByText(row.summary)).toBeNull()
  expect(change).not.toHaveBeenCalled()
})
