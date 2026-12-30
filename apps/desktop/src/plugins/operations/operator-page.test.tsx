import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { OperatorPage } from './operator-page'

afterEach(cleanup)

const card = {
  active: true,
  epoch: 7,
  browse: false,
  reports: [],
  stops: [],
  experiences: [],
  candidates: [],
  drafts: [],
  tasks: [
    {
      id: 'r',
      topic_id: 't',
      topic: '咖啡店',
      label: '试运营样稿',
      status: 'review',
      revision: 3,
      reason: '先确认营业时间',
      window: ['09:00', '18:00'],
      instruction: '',
      expected_output: '一份待审稿件'
    }
  ]
}

it('approves only the displayed task revision in the owning topic', async () => {
  const rest = vi.fn().mockResolvedValue(card)
  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByRole('button', { name: '批准执行' }))
  await waitFor(() =>
    expect(rest).toHaveBeenCalledWith('/operator/tasks/r', {
      method: 'POST',
      body: expect.objectContaining({ epoch: 7, revision: 3, target_topic: 't', action: 'approve' })
    })
  )
})
it('keeps superseded weekly evidence visible without recommending the old next step', async () => {
  const rest = vi.fn().mockResolvedValue({ ...card, weekly: [{
    id: 'old', day: '2026-12-01', topic: '咖啡店', superseded: true, judgment: '咖啡咨询增加',
    next_action: '增加内容', reconsider_if: '咨询减少', evidence: [{ name: '咨询', value: 6, unit: '次' }]
  }] })

  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} tab="reports" />)
  expect(await screen.findByText(/指标已更新，本周判断已停用/)).toBeTruthy()
  expect(screen.getByText(/咖啡咨询增加/)).toBeTruthy()
  expect(screen.getByText(/咨询 6次/)).toBeTruthy()
  expect(screen.queryByText(/下一步 增加内容/)).toBeNull()
})
it('a stopped business can inspect its plan without authorizing work', async () => {
  const rest = vi.fn().mockResolvedValue({ ...card, active: false })
  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} />)
  expect((await screen.findByRole('button', { name: '批准执行' })).closest('fieldset')?.disabled).toBe(true)
})

it('shows current planning limits without resuming the business or enabling a lesson', async () => {
  const rest = vi.fn().mockResolvedValue({
    ...card,
    active: false,
    planning_limits: [{ topic_id: 't', topic: '咖啡店', notes: ['小红书账号未绑定', '手动平台已停用'] }]
  })

  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} tab="options" />)
  const summary = await screen.findByText('执行条件待核对 · 1 个主题')
  fireEvent.click(summary)
  expect(screen.getByText('小红书账号未绑定').closest('details')?.open).toBe(true)
  expect(screen.getByText('手动平台已停用').closest('details')?.querySelector('button')).toBeNull()
  expect(rest).toHaveBeenCalledOnce()
})

it('keeps uncertain tasks visible and separate from closed tasks without retrying them', async () => {
  const rest = vi.fn().mockResolvedValue({ ...card, tasks: [
    { ...card.tasks[0], status: 'needs_attention', detail: '先到平台核对' },
    { ...card.tasks[0], id: 'done', status: 'completed' }
  ] })

  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} />)
  await screen.findByText('需要核对 · 1')
  expect(screen.getByText('先到平台核对').closest('details')).toBeNull()
  expect(screen.getByText('其他执行记录 · 1')).toBeTruthy()
  expect(screen.getByRole('button', {name:'核对该主题的执行记录'})).toBeTruthy()
  expect(rest).toHaveBeenCalledOnce()
})

it('defaults feedback to this topic and never grants a reply permission from a plain observation', async () => {
  const rest = vi.fn().mockResolvedValue(card)
  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} tab="experience" topicFeedback />)
  const field = await screen.findByLabelText(/经验或已核实的答复/)
  fireEvent.change(field, { target: { value: '读者更关心冲泡时间' } })
  fireEvent.click(screen.getByText('保存业务经验'))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/operator/experiences', {
    method: 'POST', body: expect.objectContaining({
      category: '受众反馈', statement: '读者更关心冲泡时间', question: '', topic_only: true, epoch: 7
    })
  }))
})

const adjusted = {
  ...card.tasks[0],
  label: '选题', can_undo: true, decision_revision: 3, instruction: '写冲泡教程', basis: ['顾客提问'],
  changes: [{
    actor: 'agent', at: '2026-12-19T09:00:00Z', revision: 3, state: 'review',
    goal: '提高复访', previous_reason: '今日选题', previous_instruction: '介绍豆种', instruction: '写冲泡教程',
    counter_basis: ['上一篇教程收藏偏低'], review_on: '2026-12-26', reconsider_if: '复访下降',
    alternatives: [{ instruction: '写冲泡教程', reason: '顾客咨询', score: 3, factors: [4, 3, 2, 3, 80] }]
  }]
}

it('shows the basis and counterevidence and confirms only the displayed revision of an undo', async () => {
  const rest = vi.fn().mockResolvedValue({ ...card, tasks: [adjusted] })
  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} />)
  await screen.findByText(/提高复访/)
  expect(screen.getByText(/上一篇教程收藏偏低/)).toBeTruthy()
  expect(screen.getByText(/2026-12-26/)).toBeTruthy()
  expect(screen.getByText(/复访下降/)).toBeTruthy()
  expect(screen.getByText(/相对估计.*成本 2.*风险 3/)).toBeTruthy()
  const undo = screen.getByRole('button', { name: '撤销本次调整' })
  expect(screen.queryByRole('textbox', {name: '本次任务要求'})).toBeNull()
  fireEvent.click(screen.getByRole('button', {name:'调整任务'}))
  fireEvent.change(screen.getByLabelText('本次任务要求'), { target: { value: '先保留草稿' } })
  expect(undo.hasAttribute('disabled')).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: '放弃修改' }))
  fireEvent.click(undo)
  const confirm = await screen.findByRole('button', { name: '恢复原计划' })
  expect(screen.getByRole('dialog').textContent).toContain('介绍豆种')
  expect(rest.mock.calls.some(([path]) => path.startsWith('/operator/tasks/'))).toBe(false)
  fireEvent.click(confirm)
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/operator/tasks/r', {
    method: 'POST', body: { action: 'undo', epoch: 7, target_topic: 't', revision: 3 }
  }))
})

it('allows reversing an automatic skip but not a historical or already confirmed task', async () => {
  const rest = vi.fn().mockResolvedValue({
    ...card,
    tasks: [
      { ...adjusted, status: 'skipped', label: '随便逛逛' },
      { ...adjusted, status: 'ready', id: 'confirmed', can_undo: false },
      { ...adjusted, status: 'completed', id: 'done', can_undo: false }
    ]
  })

  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByText('其他执行记录 · 2'))
  const buttons = screen.getAllByRole('button', { name: '撤销本次调整' })
  expect(buttons).toHaveLength(1)
  expect(buttons[0].closest('article')?.textContent).toContain('随便逛逛')
})

it('按状态筛选任务，切回全部时保留未保存的要求，展开详情不会执行任务', async () => {
  const rest = vi.fn().mockResolvedValue({...card, tasks: [
    {...card.tasks[0], status:'review'}, {...card.tasks[0],id:'second',label:'写稿',status:'ready', expected_output:'另一份稿件'}
  ]})

  render(<OperatorPage ctx={{rest} as unknown as PluginContext} />)
  const review = await screen.findByRole('button',{name:'等我处理 1 项'})
  fireEvent.click(review)
  expect(screen.queryByRole('heading',{name:'写稿'})).toBeNull()
  fireEvent.click(screen.getByRole('button',{name:'详情'}))
  expect(screen.getByText(/预期结果.*一份待审稿件/).closest('[hidden]')).toBeNull()
  fireEvent.click(screen.getByRole('button',{name:'调整任务'}))
  fireEvent.change(screen.getByRole('textbox',{name:'本次任务要求'}),{target:{value:'等新素材'}})
  fireEvent.click(screen.getByRole('button',{name:'待执行 1 项'}))
  expect(screen.getByRole('heading',{name:'写稿'})).toBeTruthy()
  fireEvent.click(screen.getByRole('button',{name:'全部任务'}))
  expect(screen.getByRole<HTMLTextAreaElement>('textbox',{name:'本次任务要求'}).value).toBe('等新素材')
  expect(rest).toHaveBeenCalledOnce()
})
