import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { Coach } from './coach'
import type { Room } from './types'

afterEach(cleanup)

function room() {
  return {
    run: vi.fn(async () => true), pick: vi.fn(), busy: '',
    data: {
      active: true, platform: 'zhihu', paused: true, days: 30, stats: { count: 1, problems: [] },
      sessions: [{ versions: [{ id: 'review', title: '采访前的准备' }] }],
      unavailable_reviews: ['review'],
      rules: [{ id: 'rule', basis: 'shown', state: '候选', count: 1, total: 1, text: '精简重复表述', scene: '经验分享', sources: ['valid'] }]
    }
  } as unknown as Room
}

it('explains paused suggestions and opens the unavailable training exercise without activating it', () => {
  const model = room()
  render(<Coach room={model} />)
  expect(screen.getByText('已暂停参考')).toBeTruthy()
  fireEvent.click(screen.getByText('1 篇训练稿暂不参与写作'))
  expect(screen.getByText(/原稿、引用资料或配图已变化/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '查看训练稿 · 采访前的准备' }))
  expect(model.pick).toHaveBeenCalledWith('review')
  expect(model.run).not.toHaveBeenCalled()
})

it('keeps the clear control when all linked material is unavailable and works with older catalogs', () => {
  const model = room()
  model.data.rules = []
  const view = render(<Coach room={model} />)
  expect(screen.getByRole('button', { name: '清空本平台记忆' })).toBeTruthy()
  const older = { ...model, data: { ...model.data, unavailable_reviews: undefined } }
  view.rerender(<Coach room={older} />)
  expect(screen.queryByText(/暂不参与写作/)).toBeNull()
  expect(model.run).not.toHaveBeenCalled()
})

it('explains excluded copies and opens the earlier review without changing the rule', () => {
  const model = room()
  model.data.unavailable_reviews = []
  model.data.rules[0].earlier = ['review']
  render(<Coach room={model} />)
  fireEvent.click(screen.getByText('候选'))
  expect(screen.getByText(/1\/1 篇支持/)).toBeTruthy()
  fireEvent.click(screen.getByText('另有 1 次较早批改未计票'))
  fireEvent.click(screen.getByRole('button', { name: '查看较早批改 · 采访前的准备' }))
  expect(model.pick).toHaveBeenCalledWith('review')
  expect(model.run).not.toHaveBeenCalled()
})

it('confirms only the support that was shown', () => {
  const model = room()

  render(<Coach room={model} />)
  fireEvent.click(screen.getByText('候选'))
  fireEvent.click(screen.getByRole('button', { name: '确认' }))
  expect(model.run).toHaveBeenCalledWith('rule', { decision: 'on', rule: 'rule', basis: 'shown' })
})

it('keeps imported guidance inactive until the displayed requirement is individually confirmed', async () => {
  const model = room()
  model.data.rules = [{ id: 'imported', basis: 'displayed', scene: '经验分享', state: '已停用',
    pending_review: true, text: '先说适用条件', sources: [] }]

  const page = render(<Coach room={model} />)
  const review = () => fireEvent.click(screen.getByRole('button', { name: '核对并启用' }))

  fireEvent.click(screen.getByText('迁入待核对'))
  review()
  expect(await screen.findByText(/经验分享 · 先说适用条件/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '取消' }))
  expect(model.run).not.toHaveBeenCalled()
  review()
  page.rerender(<Coach room={{ ...model, data: { ...model.data, stamp: 'another' } }} />)
  expect(screen.queryByRole('button', { name: '启用这条写法' })).toBeNull()
  review()
  fireEvent.click(await screen.findByRole('button', { name: '启用这条写法' }))
  expect(model.run).toHaveBeenCalledTimes(1)
  expect(model.run).toHaveBeenCalledWith('rule', { decision: 'on', rule: 'imported', basis: 'displayed' })
})
