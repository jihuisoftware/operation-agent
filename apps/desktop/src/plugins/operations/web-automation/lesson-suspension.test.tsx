import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { LessonLibrary, type Library } from './lesson-library'
import { LessonSuspension, PendingListChanges } from './lesson-versions'

afterEach(cleanup)

const entry = { blocked: true, version: 2, passes: 2, previous: false, erase: 'proof' }

const library: Library = {
  issued: 1, group: 'comments', actor: 'owner', sample: 'sample', generation: 5, version: 3,
  items: [
    { ...entry, channel: 'articles:comments', suspension: { reason: 'layout', changes: ['marker', 'text'] } },
    { ...entry, channel: 'videos:comments', suspension: { reason: 'manual', changes: [] } },
    { ...entry, channel: 'legacy' }
  ]
}

it('distinguishes the confirmed change from a manual pause and an older freeze without guessing', () => {
  const run = vi.fn()

  render(<LessonLibrary library={library} origin="https://shop.invalid" run={run} />)
  const [articles, videos, legacy] = screen.getAllByRole('listitem')

  expect(within(articles).getByText(/上次确认的变化 · 评论标识、评论正文位置/)).toBeTruthy()
  expect(within(videos).getByText(/已手动停用/)).toBeTruthy()
  expect(within(legacy).getByText(/未记录停用原因/)).toBeTruthy()
  expect(screen.getAllByText(/分别打开两个新页面验证/)).toHaveLength(3)
  expect(screen.queryByRole('button', { name: /停用/ })).toBeNull()
  fireEvent.click(within(articles).getByRole('button', { name: /删除/ }))
  expect(run).not.toHaveBeenCalled()
})

it('shows only the relevant field categories and clears the guidance for a new demonstration', () => {
  const view = render(<LessonSuspension draft state={{ blocked: true,
    suspension: { reason: 'layout', changes: ['route', 'labels', 'order'] } }} />)

  expect(screen.getByText(/页面路径或新建用途、字段标签、填写顺序。请在空白新建页重新示范/)).toBeTruthy()
  view.rerender(<LessonSuspension draft state={{ blocked: true,
    suspension: { reason: 'layout', changes: ['marker'] } }} />)
  expect(screen.getByText(/未记录停用原因/)).toBeTruthy()
  expect(screen.queryByText(/评论标识/)).toBeNull()
  view.rerender(<LessonSuspension draft state={{ blocked: false }} />)
  expect(view.container.textContent).toBe('')
})

it('explains a changed comment layout before confirmation and offers no operation of its own', () => {
  const view = render(<PendingListChanges changes={['route', 'list', 'marker']} />)

  expect(screen.getByRole('status').textContent).toContain('页面路径或栏目识别方式、列表结构、评论标识')
  expect(screen.getByRole('status').textContent).toContain('确认后原规则将冻结')
  expect(screen.queryByRole('button')).toBeNull()
  view.rerender(<PendingListChanges />)
  expect(view.container.textContent).toBe('')
})
