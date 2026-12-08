import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, expect, it, vi } from 'vitest'

import { type ModelBudget, ModelBudgetFields } from './model-budget-fields'
import { BudgetEditor } from './token-usage/budget-settings'

afterEach(cleanup)

it('edits raw tokens in millions and distinguishes unlimited from zero', () => {
  const changed = vi.fn()

  function Harness() {
    const [value, change] = useState<number | null>(50_000)

    return <ModelBudgetFields onChange={next => { changed(next); change(next) }} value={value} />
  }

  render(<Harness />)
  const limit = screen.getByRole('spinbutton', { name: '当前主题每日上限（百万 Token）' }) as HTMLInputElement
  expect(limit.value).toBe('0.05')
  fireEvent.change(limit, { target: { value: '2.5' } })
  expect(changed).toHaveBeenLastCalledWith(2_500_000)
  const unlimited = screen.getByRole('checkbox', { name: '不限 Token' })
  fireEvent.click(unlimited)
  expect(limit.disabled).toBe(true)
  expect(changed).toHaveBeenLastCalledWith(null)
  fireEvent.click(unlimited)
  expect(limit.value).toBe('2.5')
  fireEvent.change(limit, { target: { value: '0' } })
  expect(changed).toHaveBeenLastCalledWith(0)
})

it('saves the shared budget explicitly with its revision and shows usage', async () => {
  const snapshot = { version: 3, config: { tokens: 1_000_000 }, day: '2026-11-03', usage: { calls: 17, tokens: 1234, unknown: 1, pending: 0 } }
  const rest = vi.fn(async (_path: string, options?: { method?: string; body: { config: ModelBudget; version: number } }) => options?.method === 'PUT' ? { ...snapshot, version: 4, config: options.body.config } : snapshot)
  render(<BudgetEditor ctx={{ rest } as unknown as PluginContext} path="/model-budget" readOnly={false} shared />)
  const limit = await screen.findByRole('spinbutton', { name: '全部主题共享每日上限（百万 Token）' })
  fireEvent.change(limit, { target: { value: '300' } })
  expect(rest.mock.calls.some(([, options]) => options?.method === 'PUT')).toBe(false)
  fireEvent.click(screen.getByRole('button', { name: '保存共享预算' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/model-budget', { method: 'PUT', body: { version: 3, config: { tokens: 300_000_000 } } }))
  expect(await screen.findByText('共享预算已保存')).toBeTruthy()
  expect(screen.getByText(/正常调用 17 次/)).toBeTruthy()
})

it.each([[false, 10], [true, 20]] as const)('uses the scope default when first switching off unlimited (shared=%s)', async (shared, millions) => {
  const rest = vi.fn(async () => ({ version: 1, config: { tokens: null } }))
  render(<BudgetEditor ctx={{ rest } as unknown as PluginContext} path="/model-budget" readOnly={false} shared={shared} />)
  fireEvent.click(await screen.findByRole('checkbox', { name: '不限 Token' }))
  const input = screen.getByRole('spinbutton') as HTMLInputElement
  expect(input.valueAsNumber).toBe(millions)
  fireEvent.change(input, { target: { value: String(millions - 1) } })
  expect(input.valueAsNumber).toBe(millions - 1)
})
