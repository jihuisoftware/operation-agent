import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeAll, expect, it, vi } from 'vitest'

import { ExperienceEntry } from '@/plugins/operations/experience-entry'
import { OperatorPage } from '@/plugins/operations/operator-page'

import { discoverBundledPlugins } from './plugins'

vi.mock('./runtime-loader', () => ({ watchRuntimePlugins: vi.fn() }))
beforeAll(async () => { await discoverBundledPlugins() })
afterEach(cleanup)

const row = { id: 'experience', topic_id: 'original-topic', platform: '知乎', revision: 7,
  created: '2027-01-01T02:15:00Z', category: '平台特点', status: 'adopted', statement: '先说明采访目的',
  assets: [], evidence: [], trial_work: { state: 'applied' as const, version: 'work-review' } }

const work = {
  id: 'early-manuscript', revision: 3, title: '一月门店访谈', day: '2027-01-01',
  publication_day: '2027-01-02', publication_account: 'author', publication_url: 'https://www.zhihu.com/question/123/answer/456',
  application: { state: 'applied', version: 'work-review', can_confirm: false, variable: row.statement, metric: '有效咨询' },
  history: [{ at: '2027-01-02T04:15:00Z', state: 'applied' }, { at: '2027-01-02T01:05:00Z', state: 'skipped' }]
}

const path = '/operator/experiences/experience/trial?revision=7&version=work-review'

it('opens the actual older work and withdraws using the publication revision, leaving the preference alone', async () => {
  const writes: unknown[] = []

  const rest = vi.fn(async (url: string, opts?: {body: unknown}) => {
    if (opts?.body) {
      writes.push([url, opts.body])

      return { state: 'withdrawn' }
    }

    if (url === path) {return work}

    const current = writes.length ? { ...row, trial_work: { state: 'withdrawn', version: 'updated' } } : row

    return { active: true, epoch: 4, tasks: [], reports: [], stops: [], experiences: [current], candidates: [], drafts: [] }
  })

  render(<OperatorPage ctx={{ rest } as unknown as PluginContext} tab="experience" />)
  const summary = await screen.findByText(/公开作品 · 已确认采用/)

  expect(screen.getByText('已采用')).toBeTruthy()
  expect(rest.mock.calls.some(([url]) => url === path)).toBe(false)
  fireEvent.click(summary)
  await screen.findByText(work.title)
  expect(screen.getByText(work.publication_url)).toBeTruthy()
  expect(screen.getByRole('list', { name: '最近的采用记录' }).textContent).toContain('实际未采用')
  expect(writes).toHaveLength(0)
  fireEvent.click(screen.getByLabelText('撤回本次判断'))
  fireEvent.click(screen.getByRole('button', { name: '确认撤回判断' }))
  await screen.findByText(/公开作品 · 已撤回确认/)
  expect(screen.getByText('已采用')).toBeTruthy()
  expect(writes).toEqual([['/operator/trials/early-manuscript', { action: 'application', epoch: 4, revision: 3,
    target_topic: row.topic_id, choice: 'withdrawn', version: 'work-review' }]])
})

it('drops a delayed response when the trial changes and hides unconfirmed guidance', async () => {
  let finish!: (data: typeof work) => void
  const rest = vi.fn(() => new Promise<typeof work>(resolve => { finish = resolve }))
  const props = { ctx: { rest } as unknown as PluginContext, change: vi.fn(), changeApplication: vi.fn() }
  const view = render(<ExperienceEntry {...props} row={row} />)

  fireEvent.click(screen.getByText(/查看作品与采用记录/))
  await waitFor(() => expect(rest).toHaveBeenCalledTimes(1))
  view.rerender(<ExperienceEntry {...props} row={{ ...row, conclusion: '旧结论', guidance: 'prefer',
    trial_work: { state: 'unavailable' } }} />)
  finish(work)
  expect(await screen.findByText(/关联无法核对/)).toBeTruthy()
  expect(screen.queryByText(work.title)).toBeNull()
  expect(screen.queryByText(/优先小范围复用/)).toBeNull()
  expect(screen.getByText(/原复盘（暂不用于改排）/)).toBeTruthy()
  expect(props.changeApplication).not.toHaveBeenCalled()
})
