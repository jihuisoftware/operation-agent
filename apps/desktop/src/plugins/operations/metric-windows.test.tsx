import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { BusinessDirection } from './business-direction'
import { ExperienceEntry } from './experience-entry'
import { TrialRecord } from './trial-record'

afterEach(cleanup)

const draft = { id: 'draft', topic_id: 'topic', day: '2026-12-10', title: '活动指南', platform: '论坛',
  account: '人工发布', revision: 0, body: '正文', trial_started: '2026-12-10T08:00:00Z' }

it.each(['waiting', 'assigned', 'locked'] as const)('shows the one-day trial disposition without starting another one: %s', trial_state => {
  const change = vi.fn()

  const row = { ...draft, created: draft.trial_started, category: '内容实验', statement: '试用问句标题',
    status: 'observing', assets: [], evidence: [], trial_state,
    experiment: {metric:'阅读',variable:'标题',control:'old',start:'2026-12-10'} }

  render(<ExperienceEntry change={change} ctx={{} as PluginContext} row={row} />)
  expect(screen.queryByText('加入今天的任务')).toBeNull()

  if(trial_state==='locked'){
    expect(screen.queryByText('撤回今天的试验')).toBeNull()
    expect(screen.getByText(/已开始或安排已变化/)).toBeTruthy()
  } else {
    fireEvent.click(screen.getByRole('button',{name:'撤回今天的试验'}))
    expect(change).toHaveBeenCalledWith('cancel_trial')
  }
})

it.each([true,false])('explains stale evidence and only accepts an explicitly reviewed comparison, ready %s', async ready=>{
  const row={...draft, created:draft.trial_started, category:'内容实验',statement:'原判断',
    status:'adopted',evidence:[],assets:[],unverified_metric:true,metric_change:'本期读数发生变化',
    guidance:'observe' as const, experiment:{metric:'咨询',variable:'配图',control:'无配图',start:'2026-12-10'}}

  const rest=vi.fn().mockResolvedValue({
    day:'2026-12-12',platform:'forum',account_id:'store',name:'咨询',definition:'去重咨询',unit:'次',window_hours:24,
    sample_size:ready?2:1,missing:1,conflicts:1,
    ...(ready?{comparison:'stamp',text:'新判断',evidence:[{content_id:'tea',value:0,source:'录入'}]}:{})
  })

  const change=vi.fn()
  render(<ExperienceEntry change={change} ctx={{rest} as unknown as PluginContext} row={row}/>)
  expect(screen.queryByText('以后都这样')).toBeNull()
  expect(screen.queryByText('加入今天的任务')).toBeNull()
  expect(screen.getByText(/本期读数发生变化/)).toBeTruthy()
  expect(screen.queryByText(/积累下一期样本|等待可用任务/)).toBeNull()
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('核对最新读数'))
  await screen.findByText(/去重咨询/)
  expect(change).not.toHaveBeenCalled()

  if (!ready) {
    expect(screen.getByText(/至少两篇/)).toBeTruthy()
    expect(screen.queryByText('更新为观察中')).toBeNull()

    return
  }

  expect(screen.getByText(/0次/)).toBeTruthy()
  fireEvent.click(screen.getByText('更新为观察中'))
  expect(change).toHaveBeenCalledWith('refresh_metrics',{comparison:'stamp'})
})

it('distinguishes historical, date-only and timed trial evidence from the review date', () => {
  const base = { definition: '有效咨询', unit: '次', value: 2, baseline: 1, window_hours: 24 }
  const first = '2026-12-10T15:00:00Z'
  const last = '2026-12-10T16:00:01Z'

  const row = { ...draft, created: draft.trial_started, category: '内容实验', statement: '换成问句标题',
    status: 'observing', assets: [], evidence: [], conclusion: '避免重复', observations: [
      { ...base, day: '2026-11-27' },
      { ...base, day: '2026-12-04', sample_times: null },
      { ...base, day: '2026-12-11', sample_times: { first, last }, superseded: true },
      { ...base, day: '2026-12-18', sample_times: { first: '2026-12-17T14:00:00Z', last: '2026-12-17T14:00:00Z' } }
    ] }

  const { container } = render(<ExperienceEntry change={vi.fn()} ctx={{} as PluginContext} row={row} />)
  expect(screen.getByText('历史记录未保留采样时刻')).toBeTruthy()
  expect(screen.getByText('仅按经营日期核对')).toBeTruthy()
  expect(Array.from(container.querySelectorAll('time'), el => el.dateTime)).toEqual([first, last, '2026-12-17T14:00:00Z'])
  expect(screen.getByText(/复盘于 2026-12-11/)).toBeTruthy()
  expect(screen.getByText(/本期不再用于改排/)).toBeTruthy()
  expect(screen.getByText('原复盘（指标已更新） · 避免重复')).toBeTruthy()
})

it('binds the publication to an account and collects the observation length independently of its definition', () => {
  const change = vi.fn(async () => {})
  const { rerender } = render(<TrialRecord change={change} row={draft} />)
  fireEvent.click(screen.getByText(/活动指南/))
  fireEvent.change(screen.getByLabelText('公开作品链接'), { target: { value: 'https://forum.example/p/1' } })
  const publish = screen.getByRole('button', { name: '登记已人工发布' })
  fireEvent.click(publish)
  expect(change).not.toHaveBeenCalled()
  fireEvent.change(screen.getByLabelText('发布账号标识'), { target: { value: 'storeA' } })
  fireEvent.click(publish)
  expect(change).toHaveBeenCalledWith('release', { url: 'https://forum.example/p/1', account_id: 'storeA' })
  rerender(<TrialRecord change={change} row={{ ...draft, revision: 1, publication_account: 'storeA',
    publication_url: 'https://forum.example/p/1' }} />)
  expect(screen.queryByLabelText('发布账号标识')).toBeNull()
  const fields = { 观察日期: '2026-12-11', 指标名称: '咨询', 数值: '0', 单位: '次', 统计口径: '去重咨询' }

  for (const [label, value] of Object.entries(fields)) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } })
  }

  const measure = screen.getByRole('button', { name: '登记指标' })
  fireEvent.click(measure)
  expect(change).toHaveBeenCalledTimes(1)
  fireEvent.change(screen.getByLabelText('观察时长（小时）'), { target: { value: '24' } })
  fireEvent.click(measure)
  expect(change).toHaveBeenCalledWith('measure', expect.objectContaining({ value: '0', window_hours: '24' }))
  fireEvent.change(screen.getByLabelText('采样端'), { target: { value: 'app' } })
  fireEvent.click(measure)
  expect(change).toHaveBeenCalledTimes(2)
  fireEvent.change(screen.getByLabelText('采样时刻（本机时间）'), { target: { value: '12:05' } })
  fireEvent.click(measure)
  expect(change).toHaveBeenCalledWith('measure', expect.objectContaining({
    surface: 'app', observed_at: new Date('2026-12-11T12:05').toISOString()
  }))
})

it('shows the duration and denominators and keeps missing readings distinct from zero', () => {
  const signal = { dimension: '业务结果', name: '咨询', platform: '论坛', account_id: 'storeA',
    definition: '去重咨询', unit: '次', samples: [2, 0], previous: 0, value: null, missing: [1, 3], window_hours: 24,
    conflicts: [0, 1], latest_samples: [{ surface: 'app', observed_at: '2026-12-03T02:05:00Z' }, null] }

  render(<BusinessDirection strategy={{ topics: [
    { topic_id: 't', topic: '咖啡', day: draft.day, reason: '测试', goal: '经营', direction: '继续观察', signals: [signal] }
  ] }} />)
  fireEvent.click(screen.getByRole('button', { name: '咖啡 · 查看数据' }))
  expect(screen.getByRole('dialog', { name: '咖啡' }).textContent).toContain('测试')
  expect(screen.getByText('观察 24 小时')).toBeTruthy()
  expect(screen.getByText('0次')).toBeTruthy()
  expect(screen.getByText('暂无数据')).toBeTruthy()
  expect(screen.getByText('有效 2 / 0')).toBeTruthy()
  expect(screen.getByText('缺失 1 / 3')).toBeTruthy()
  expect(screen.getByText('其中读数冲突 0 / 1')).toBeTruthy()
  expect(screen.getByText(/最近采样 · 手机/).querySelector('time')?.dateTime).toBe('2026-12-03T02:05:00Z')
})
