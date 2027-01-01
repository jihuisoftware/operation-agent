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

it('confirms only the support that was shown', () => {
  const model = room()

  render(<Coach room={model} />)
  fireEvent.click(screen.getByText('候选'))
  fireEvent.click(screen.getByRole('button', { name: '确认' }))
  expect(model.run).toHaveBeenCalledWith('rule', { decision: 'on', rule: 'rule', basis: 'shown' })
})
