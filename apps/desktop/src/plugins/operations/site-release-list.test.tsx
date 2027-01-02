import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { type Release, Releases } from './site-release-list'

afterEach(cleanup)

const row: Release = {
  id: 'attempt', content_id: 'post', revision: 2, name: '抖音', account_id: 'local',
  at: '2027-01-01T08:00:00Z', title: '手记', state: 'blocked', timeout: 'pickup', detail: '等待领取超时'
}

it('only offers closing an unclaimed timeout and never resubmits it', () => {
  const submit = vi.fn()

  const view = render(<Releases busy={false} items={[row]} submit={submit} />)

  expect(screen.getAllByRole('button')).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: '结束未领取任务' }))
  expect(submit).toHaveBeenCalledWith(row, 'cancel')
  view.rerender(<Releases busy={false} items={[{ ...row, timeout: undefined }]} submit={submit} />)
  expect(screen.queryByRole('button')).toBeNull()
  view.rerender(<Releases busy={false} items={[row]} readOnly submit={submit} />)
  expect(screen.queryByRole('button')).toBeNull()
})

it.each([
  ['unknown', 'send', '只读核对作品'],
  ['unknown', 'check', '只读核对作品'],
  ['published', 'check', '更新公开数据']
] as const)('only checks the original after a %s %s timeout', (state, timeout, label) => {
  const submit = vi.fn()
  const entry = { ...row, state, timeout, detail: '请核对原作品' }

  render(<Releases busy={false} items={[entry]} submit={submit} />)
  expect(screen.getAllByRole('button')).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: label }))
  expect(submit).toHaveBeenCalledWith(entry, 'check')
})
