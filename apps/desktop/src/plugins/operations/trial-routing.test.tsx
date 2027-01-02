import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { ExperienceEntry } from './experience-entry'

afterEach(cleanup)

const base = {
  id: 'review', topic_id: 'topic', platform: '知乎', revision: 3, created: '2027-01-02T08:00:00Z',
  category: '平台特点', statement: '先说采访目的', status: 'observing', assets: [], evidence: []
}

it('explains a waiting experiment and names the matching task once assigned', () => {
  const change = vi.fn()
  const ctx = {} as PluginContext

  const view = render(<ExperienceEntry change={change} ctx={ctx} row={{ ...base, trial_state: 'waiting' }} />)
  expect(screen.getByText(/正在等待同平台的任务/)).toBeTruthy()
  expect(screen.queryByText('加入今天的任务')).toBeNull()
  view.rerender(<ExperienceEntry change={change} ctx={ctx}
    row={{ ...base, trial_state: 'assigned', trial_target: '知乎 · 试运营样稿' }} />)
  expect(screen.getByText('关联任务 · 知乎 · 试运营样稿')).toBeTruthy()
  expect(screen.queryByText(/正在等待同平台/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '撤回今天的试验' }))
  expect(change).toHaveBeenCalledExactlyOnceWith('cancel_trial')
})

it.each(['assigned', 'locked'] as const)('flags older mismatches without unlocking a task in state %s', state => {
  const change = vi.fn()

  render(<ExperienceEntry change={change} ctx={{} as PluginContext}
    row={{ ...base, trial_state: state, trial_target: '抖音 · 试运营样稿', trial_mismatch: true }} />)
  expect(screen.getByText(/任务平台或账号与原经验不符/)).toBeTruthy()
  expect(screen.getByText(/关联任务 · 抖音/)).toBeTruthy()
  expect(Boolean(screen.queryByText('撤回今天的试验'))).toBe(state === 'assigned')
  expect(change).not.toHaveBeenCalled()
})
