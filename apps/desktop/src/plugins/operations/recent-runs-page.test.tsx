import { type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { RecentRunsPage } from './recent-runs-page'
import { scopedContext } from './workspace-state'

afterEach(cleanup)

it('opens a saved failure, then browses the current topic’s latest and older executions', async () => {
  const failure = { id: 'run:1', stage: 'research', state: 'failed', started: '2026-12-06T12:00:00Z', detail: '采集失败：database is locked' }
  const older = { ...failure, id: 'older', state: 'completed', started: '2026-12-05T10:00:00Z', detail: '已保存两条来源' }
  const scope = { business_id: 'b', topic_id: 't' }
  const owner = { connectionId: 'local', profile: 'work' }

  const rest = vi.fn(async (path: string) => {
    const query = new URLSearchParams(path.split('?')[1])

    if (query.get('record')) {return { runs: [failure] }}

    return query.get('before') === '50' ? { runs: [older] } : { runs: [failure], next: '50' }
  })

  const ctx = scopedContext({ rest } as unknown as PluginContext, owner, scope)
  render(<MemoryRouter initialEntries={['/cron?tab=recent&record=run%3A1&business_id=b&topic_id=t']}><RecentRunsPage ctx={ctx} /></MemoryRouter>)
  const detail = await screen.findByText(failure.detail)
  expect(detail.closest('details')?.open).toBe(true)
  expect(rest).toHaveBeenCalledWith('/library/history?before=0&filter=&record=run%3A1&business_id=b&topic_id=t', { owner })
  fireEvent.click(screen.getByText('查看全部执行记录'))
  fireEvent.click(await screen.findByText('更早记录'))
  const past = await screen.findByText(older.detail)
  expect(past.closest('details')?.querySelector('time')?.dateTime).toBe(older.started)
  fireEvent.click(screen.getByText('返回最新'))
  expect(await screen.findByText(failure.detail)).toBeTruthy()
})
