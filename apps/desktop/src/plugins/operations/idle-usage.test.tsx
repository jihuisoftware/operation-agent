import { act, cleanup, renderHook } from '@testing-library/react'
import type { PluginContext } from '@hermes/plugin-sdk'
import { afterEach, it, expect, vi } from 'vitest'
import { useUsage } from './token-usage/data'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.restoreAllMocks()
})

it('shares in-flight usage only within one context and resumes after a simulated day hidden', async () => {
  vi.useFakeTimers()
  let hidden = false
  vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden)
  const rest = vi.fn().mockResolvedValue({ tokens: 9 })
  const other = vi.fn().mockResolvedValue({ tokens: 22 })
  const ctx = { rest } as unknown as PluginContext
  const second = { rest: other } as unknown as PluginContext
  const { result } = renderHook(() => [
    useUsage<{ tokens: number }>(ctx, '/usage'),
    useUsage<{ tokens: number }>(ctx, '/usage'),
    useUsage<{ tokens: number }>(second, '/usage')
  ])
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1)
  })
  expect(rest).toHaveBeenCalledOnce()
  expect(result.current.map(row => row.data?.tokens)).toEqual([9, 9, 22])
  hidden = true
  act(() => vi.advanceTimersByTime(86400000))
  expect(rest).toHaveBeenCalledOnce()
  expect(other).toHaveBeenCalledOnce()
  hidden = false
  await act(async () => {
    document.dispatchEvent(new Event('visibilitychange'))
  })
  expect(rest).toHaveBeenCalledTimes(2)
  expect(other).toHaveBeenCalledTimes(2)
})
