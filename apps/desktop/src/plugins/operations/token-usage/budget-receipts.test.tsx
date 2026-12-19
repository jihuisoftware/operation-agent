import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { BudgetReceipts } from './budget-receipts'

const scope = { business_id: 'shop', topic_id: 'a' }

const report = {
  day: '2026-12-20', page: 0, has_more: false,
  summary: { tokens: 13, reservations: 1, pending: 0, unknown: 1, missing_price: 1, amounts: { USD: '0.12', CNY: '1.3' } },
  other_days: [{ day: '2026-12-18', unknown: 2 }],
  items: [{ id: 'test-key', state: 'unknown', tokens: 13, reason: 'timeout', amount: null, currency: null, attempts: 2 }]
}

afterEach(cleanup)

it('separates partial token usage and currencies and rechecks exactly the original topic and day', async () => {
  const onChange = vi.fn()
  let settled = false

  const rest = vi.fn(async (_path: string, options?: { method: string }) => {
    if (options?.method === 'POST') {
      settled = true

      return { state: 'confirmed', tokens: 29 }
    }

    return settled ? { ...report, summary: { ...report.summary, tokens: 29, unknown: 0 },
      items: [{ ...report.items[0], tokens: 29, state: 'confirmed', reason: 'recovered' }] } : report
  })

  render(<BudgetReceipts ctx={{ rest } as unknown as PluginContext} onChange={onChange} readOnly={false} scope={scope} />)
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('查看用量回执'))
  await screen.findByText(/超过核对时限/)
  expect(screen.getByText(/0.12 USD、1.3 CNY/)).toBeTruthy()
  expect(screen.getByText(/已知 13 Token · 费用未知/)).toBeTruthy()
  fireEvent.click(screen.getByText('核对本机回执'))
  await screen.findByText(/已补记/)
  expect(screen.queryByText('核对本机回执')).toBeNull()
  expect(onChange).toHaveBeenCalledOnce()
  expect(rest.mock.calls.filter(([, options]) => options?.method === 'POST')).toEqual([
    ['/model-budget/receipts?business_id=shop&topic_id=a', { method: 'POST', body: { id: 'test-key', day: '2026-12-20' } }]
  ])
  fireEvent.change(screen.getByLabelText('其他待核对日期'), { target: { value: '2026-12-18' } })
  await waitFor(() => expect(rest).toHaveBeenLastCalledWith('/model-budget/receipts?page=0&day=2026-12-18&business_id=shop&topic_id=a'))
})

it('offers no reconciliation on archived topics and never treats missing usage as a zero bill', async () => {
  const rest = vi.fn(async () => ({ ...report, summary: { ...report.summary, amounts: {} },
    items: [{ ...report.items[0], tokens: 0, reason: 'interrupted' }] }))

  render(<BudgetReceipts ctx={{ rest } as unknown as PluginContext} onChange={vi.fn()} readOnly scope={scope} />)
  fireEvent.click(screen.getByText('查看用量回执'))
  await screen.findByText(/进程已中断/)
  expect(screen.getByText(/用量未知 · 费用未知/)).toBeTruthy()
  expect(screen.getByText(/暂无金额回执/)).toBeTruthy()
  expect(screen.queryByText('核对本机回执')).toBeNull()
})

it('drops late evidence when changing topics during reconciliation', async () => {
  let release!: (reply: unknown) => void

  const rest = vi.fn(async (_path: string, options?: { method: string }) => {
    if (options?.method === 'POST') { return new Promise(done => { release = done }) }

    return report
  })

  const props = { ctx: { rest } as unknown as PluginContext, onChange: vi.fn(), readOnly: false }
  const view = render(<BudgetReceipts {...props} key="a" scope={scope} />)
  fireEvent.click(screen.getByText('查看用量回执'))
  fireEvent.click(await screen.findByText('核对本机回执'))
  view.rerender(<BudgetReceipts {...props} key="b" scope={{ ...scope, topic_id: 'b' }} />)
  await act(async () => release({ state: 'confirmed', tokens: 29 }))
  expect(props.onChange).not.toHaveBeenCalled()
  expect(screen.queryByText(/29 Token/)).toBeNull()
  expect(rest).toHaveBeenCalledTimes(2)
})
