import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeAll, expect, it, vi } from 'vitest'

import { OperatorPage } from '@/plugins/operations/operator-page'
import { TrialRecord } from '@/plugins/operations/trial-record'

import { discoverBundledPlugins } from './plugins'

vi.mock('./runtime-loader', () => ({ watchRuntimePlugins: vi.fn() }))
beforeAll(async () => { await discoverBundledPlugins() })
afterEach(cleanup)

const application = { state: 'pending' as const, version: 'recorded-version', can_confirm: true,
  variable: '开头只问一个问题', metric: '有效咨询' }

const draft = { id: 'sample', topic_id: 'topic', day: '2027-01-01', trial_started: '2027-01-01',
  revision: 3, title: '访谈提纲', body: '从目标说起', platform: 'zhihu', publication_account: 'author',
  account: 'author', publication_url: 'https://www.zhihu.com/question/123/answer/456', application }

it('records only the operator choice for the right publication and reloads after a lost response', async () => {
  const writes: unknown[] = []

  const rest = vi.fn(async (path: string, opts?: {body: Record<string, unknown>}) => {
    if (!opts?.body) {
      const current = writes.length ? { ...application, version: 'fresh', state: 'applied' } : application

      return { active: true, epoch: 4, tasks: [], reports: [], stops: [], experiences: [], candidates: [],
        drafts: [{ ...draft, application: current }] }
    }

    writes.push([path, opts.body])
    throw new Error('断线')
  })

  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} tab="platforms" />)
  fireEvent.click(await screen.findByText(/访谈提纲.*待核对试验改动/))
  expect(screen.getByText('开头只问一个问题')).toBeTruthy()
  expect(screen.queryByText('保存采用情况')).toBeNull()
  fireEvent.click(screen.getByLabelText(/确实采用/))
  expect(writes).toHaveLength(0)
  fireEvent.click(screen.getByRole('button', { name: '保存采用情况' }))
  await screen.findByText(/已确认采用/)
  expect(writes).toEqual([['/operator/trials/sample', { action: 'application', target_topic: 'topic',
    epoch: 4, revision: 3, version: 'recorded-version', choice: 'applied' }]])
})

it('clears an unsaved choice when the evidence changes and allows only withdrawal after logout', async () => {
  const change = vi.fn().mockResolvedValue(undefined)

  const view = render(<TrialRecord change={change} row={draft} />)
  fireEvent.click(screen.getByText(/访谈提纲/))
  fireEvent.click(screen.getByLabelText(/没有采用/))
  expect(screen.getByText('保存采用情况')).toBeTruthy()
  const latest = { ...application, state: 'applied' as const, version: 'fresh', can_confirm: false }

  view.rerender(<TrialRecord change={change} row={{ ...draft, application: latest }} />)
  expect(screen.queryByText('保存采用情况')).toBeNull()
  expect(screen.queryByLabelText(/没有采用/)).toBeNull()
  fireEvent.click(screen.getByLabelText('撤回本次判断'))
  fireEvent.click(screen.getByRole('button', { name: '确认撤回判断' }))
  await waitFor(() => expect(change).toHaveBeenCalledExactlyOnceWith('application', {
    version: 'fresh', choice: 'withdrawn'
  }))
})
