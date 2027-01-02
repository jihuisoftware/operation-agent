import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { type EditDecision, EditDecisions } from './edit-decisions'
import { useWritingPreferences } from './use-writing-preferences'

afterEach(cleanup)

const accepted: EditDecision = {
  id: 'saved', time: '2027-01-02T05:23:00Z', field: 'length', scene: '经验分享', kind: 'accept',
  evidence: '最近 3 篇都缩短了正文', before: '灵活', after: '简短几句', can_undo: true
}

const ignored: EditDecision = {
  id: 'hidden', time: accepted.time, field: 'headline', scene: '日常记录', kind: 'ignore',
  evidence: '最近 4 篇有 3 篇改成问句', can_undo: true
}

function Editor({ ctx }: { ctx: PluginContext }) {
  const model = useWritingPreferences(ctx, undefined, 'zhihu')

  if (!model.data || !model.values) {return null}

  return <>
    <p>{model.values.length} · {model.values.notes}</p>
    <EditDecisions disabled={model.dirty || !!model.busy || !!model.error} items={model.data.edit_decisions}
      key={model.data.stamp} undo={decision => model.run('undo_edit_decision', { decision })} />
    {model.error && <p role="alert">{model.error}</p>}
  </>
}

function context(fail = false) {
  const values = { scene: '经验分享', headline: '自然表达', voice: '日常分享', length: '简短几句',
    visual: '跟随计划', notes: '保留手改', avoid: '' }

  const initial = { active: true, platform: 'zhihu', stamp: 'original', edit_decisions: [accepted, ignored], values }

  const rest = vi.fn(async (_path: string, options?: {body: Record<string, unknown>}) => {
    if (!options?.body) {return initial}

    if (fail) {throw new Error('冲突')}

    return { ...initial, values: { ...values, length: '灵活' }, stamp: 'changed',
      edit_decisions: [{ ...accepted, undone: accepted.time, can_undo: false }, ignored] }
  })

  return { rest, ctx: { rest } as unknown as PluginContext }
}

it('requires confirmation and sends only the selected decision, never a stale copy of the profile', async () => {
  const { ctx, rest } = context()

  render(<Editor ctx={ctx} />)
  fireEvent.click(await screen.findByText(/改稿建议记录 · 2 条/))
  expect(screen.getByText(/采纳前「灵活」/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '撤销采纳' }))
  fireEvent.click(screen.getByRole('button', { name: '取消' }))
  expect(rest).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button', { name: '撤销采纳' }))
  fireEvent.click(screen.getByRole('button', { name: '确认撤销采纳' }))
  await screen.findByText('灵活 · 保留手改')
  expect(rest).toHaveBeenLastCalledWith('/writing-preferences', { method: 'PUT',
    body: { platform: 'zhihu', action: 'undo_edit_decision', stamp: 'original', decision: 'saved' } })
  expect(screen.getByText(/已撤销采纳/)).toBeTruthy()
})

it('explains why reconsideration does not force a recommendation and never resubmits after failure', async () => {
  const { ctx, rest } = context(true)

  render(<Editor ctx={ctx} />)
  fireEvent.click(await screen.findByText(/改稿建议记录 · 2 条/))
  fireEvent.click(screen.getByRole('button', { name: '取消忽略' }))
  expect(screen.getByText(/只有当前稿件仍支持/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '确认取消忽略' }))
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('重新加载'))
  expect(rest).toHaveBeenCalledTimes(2)
  expect(rest.mock.calls[1][1]?.body.decision).toBe('hidden')
  expect(screen.getByText('简短几句 · 保留手改')).toBeTruthy()
})

it('protects pending manual changes and explains an intervening change or missing history', () => {
  const undo = vi.fn()

  const items: EditDecision[] = [ignored, { ...accepted, can_undo: false, blocked: 'changed' },
    { ...accepted, id: 'old', can_undo: false, blocked: 'history' }]

  render(<EditDecisions disabled items={items} undo={undo} />)
  fireEvent.click(screen.getByText(/改稿建议记录 · 3 条/))
  expect(screen.getByText(/后来改过/)).toBeTruthy()
  expect(screen.getByText(/缺少连续/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: '撤销采纳' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '取消忽略' }))
  expect(screen.queryByRole('button', { name: '确认取消忽略' })).toBeNull()
  expect(undo).not.toHaveBeenCalled()
})
