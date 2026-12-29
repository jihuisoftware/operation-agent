import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { Summary } from './content-library'
import { galleryProgress, ReviewDetail, ReviewFilter, ReviewProgress, VerificationProgress } from './review-progress'

afterEach(cleanup)
const row: Summary = { id: 'one', created: '2026-12-28', asset_ids: [], review_outcome: 'approved' }

it('同一篇的审核结果与发布结果并列，发布以动作回执为准', () => {
  render(
    <ReviewProgress
      editable={false}
      row={{ ...row, publication_state: 'confirmed', release: { state: 'paused' } }}
      status="已核对成功"
    />
  )
  expect(screen.getByText('审核通过')).toBeTruthy()
  expect(screen.getByText('已核对成功')).toBeTruthy()
  expect(screen.queryByText('未排期')).toBeNull()
})

it('无结论的图片检查不归为正文差，可以单独筛选', () => {
  const change = vi.fn()

  const item: Summary = {
    ...row,
    review_outcome: 'incomplete',
    quality_pass: false,
    quality_reason: '等待审核',
    automatic_review: { stage: 'visual', attempts: 2, reason: '未返回有效结果' }
  }

  render(
    <>
      <ReviewFilter change={change} counts={{ approved: 1, revise: 7, incomplete: 2, pending: 1 }} value="all" />
      <ReviewProgress editable row={item} status="待完善" />
      <ReviewDetail row={item} />
    </>
  )
  expect(screen.getByText('图片 · 检查未完成')).toBeTruthy()
  expect(screen.getByText(/已检查 2 次/)).toBeTruthy()
  expect(screen.queryByText(/等待审核/)).toBeNull()
  fireEvent.change(screen.getByLabelText('筛选审核结果'), { target: { value: 'incomplete' } })
  expect(change).toHaveBeenCalledWith('incomplete')
})

it('已提交稿件在全部作品中保留审核状态，停止核对后给出提示', () => {
  const item = { ...row, publication_state: 'submitted', tracking: { state: 'needs_attention' } }
  expect(galleryProgress(item, '已提交待核对')).toBe('审核通过 · 已提交待核对')
  render(<VerificationProgress row={item} />)
  expect(screen.getByText(/先核对原发布记录/)).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
})
