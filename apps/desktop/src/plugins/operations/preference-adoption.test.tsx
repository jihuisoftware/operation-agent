import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { AdoptedPreferences } from './preference-adoption'
import { dimensions, type StyleValues, useWritingPreferences } from './use-writing-preferences'

afterEach(cleanup)

const values: StyleValues = {
  scene: '经验分享', headline: '点明主题', voice: '日常分享', length: '灵活', visual: '跟随计划',
  notes: '原有习惯', avoid: ''
}

const proposed = { ...values, length: '详细展开', headline: '直接提问', notes: '保留访谈中的具体动作' }

async function editor(hasEdits = true) {
  const page = { active:true, stamp:'settings', platform:'zhihu', values,
    ...(hasEdits && {outcomes:{stamp:'shown', items:[], declined:0}}) }

  const rest = vi.fn(async (_url: string, opts?: {body: Record<string, unknown>}) => {
    const body = opts?.body

    if (body?.mode === 'suggest') {
      return { values: proposed, basis:{ 已采用经验:1, 平台研究:2, 已验证试验:0 }, reason:'建议原因', recommendation_stamp:'scene-review' }
    }

    if (body?.mode === 'preview') { return { title:'试写', body:'样例' } }

    return { ...page, values:body?.values ?? values }
  })

  const ctx = { rest } as unknown as PluginContext
  const { result } = renderHook(() => useWritingPreferences(ctx, undefined, 'zhihu'))

  await waitFor(() => expect(result.current.data?.stamp).toBe('settings'))

  const run = async (action: string) => {
    await act(async () => { await result.current.run(action) })

    return rest.mock.calls.at(-1)?.[1]?.body
  }

  const edit = (change: Partial<StyleValues>, accept = false) => {
    act(() => result.current.edit({ ...result.current.values!, ...change }, accept))
  }

  return { result, edit, run, rest }
}

it.each([true, false])('keeps accepted fields bound through manual editing and preview with prior edits %s', async present => {
  const { run, edit, result } = await editor(present)
  await run('suggest')
  edit({ length:proposed.length }, true)
  edit({ headline:proposed.headline }, true)
  edit({ voice:'专业务实' })
  expect(result.current.proposal).toBeUndefined()
  const expected = { recommended:true, outcome_stamp:present ? 'shown' : null, recommendation_stamp:'scene-review' }
  expect(await run('preview')).toMatchObject(expected)
  const body = await run('save')
  expect(body).toMatchObject({ ...expected, values: { length:'详细展开', headline:'直接提问', voice:'专业务实' } })
  expect(body?.recommended_fields).toEqual(expect.arrayContaining(['length', 'headline']))
  expect(JSON.stringify(body)).not.toMatch(/建议原因|保留访谈/)
})

it('never credits a suggestion that was only displayed', async () => {
  const { edit, run } = await editor()
  edit({ voice:'温柔叙述' })
  await run('suggest')
  const body = await run('save')
  expect(body?.recommended).toBe(false)
  expect(body).not.toHaveProperty('recommended_fields')
})

it('undoes one adoption to the manual draft without removing another or submitting anything', async () => {
  const { result, run, edit, rest } = await editor()
  edit({ notes:'我原先写下的要求' })
  await run('suggest')
  edit({ notes:proposed.notes }, true)
  edit({ length:proposed.length }, true)
  edit({ voice:'专业务实' })
  const labels = { ...dimensions, notes:'写作习惯', avoid:'避免使用' }
  render(<AdoptedPreferences adoption={result.current.adoption!} edit={result.current.edit}
    labels={labels} values={result.current.values!} />)
  fireEvent.click(screen.getByRole('button', { name:'撤销采纳写作习惯' }))
  expect(result.current.values).toMatchObject({ notes:'我原先写下的要求', voice:'专业务实', length:'详细展开' })
  expect(rest).toHaveBeenCalledTimes(2)
  expect(await run('save')).toMatchObject({ recommended_fields:['length'] })
  expect(result.current.adoption).toBeUndefined()
})

it('drops recommendation state when all changes are reverted', async () => {
  const { result, run, edit } = await editor()
  await run('suggest')
  edit({ length:proposed.length }, true)
  act(() => result.current.edit(result.current.data!.values))
  expect(result.current.dirty).toBe(false)
  expect(result.current.adoption).toBeUndefined()
  edit({ notes:'只保留这句' })
  expect(await run('save')).toMatchObject({ recommended:false, values:{ notes:'只保留这句', length:'灵活' } })
})

it('keeps only the prior basis and manual draft when the reviewed evidence has changed', async () => {
  const { result, run, edit, rest } = await editor()
  edit({ notes:'原先手写的要求' })
  await run('suggest')
  edit({ length:proposed.length }, true)
  edit({ notes:proposed.notes }, true)
  edit({ voice:'专业务实' })
  await run('suggest')
  await run('preview')
  expect(result.current.sample).toBeTruthy()
  rest.mockRejectedValueOnce(new Error('409 {"detail":"创作依据已变化"}'))
  const body = await run('save')

  expect(body).not.toHaveProperty('basis')
  expect(result.current.proposal).toBeUndefined()
  expect(result.current.sample).toBeUndefined()
  expect(result.current.error).toContain('创作依据已变化')
  const labels = { ...dimensions, notes:'写作习惯', avoid:'避免使用' }
  render(<AdoptedPreferences adoption={result.current.adoption!} edit={result.current.edit}
    labels={labels} values={result.current.values!} />)
  fireEvent.click(screen.getByText('采纳时的推荐依据'))
  expect(screen.getByText(/已采用经验 1 条 · 平台研究 2 条/)).toBeTruthy()
  expect(screen.queryByText(/已验证试验/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name:'撤销全部采纳' }))
  expect(result.current.values).toEqual({ ...values, notes:'原先手写的要求', voice:'专业务实' })
  expect(result.current.adoption).toBeUndefined()
  expect(rest).toHaveBeenCalledTimes(5)
  const saved = await run('save')
  expect(saved?.recommended).toBe(false)
  expect(saved).not.toHaveProperty('recommendation_stamp')
})

it('does not forget the remaining adopted field after replacing another choice and asking again', async () => {
  const { run, edit } = await editor()
  await run('suggest')
  edit({ length:proposed.length }, true)
  edit({ headline:proposed.headline }, true)
  edit({ length:'一句配文' })
  expect(await run('suggest')).toMatchObject({ recommended:true, recommendation_stamp:'scene-review' })
  expect(await run('save')).toMatchObject({ recommended_fields:['headline'], values:{ length:'一句配文' } })
})

it('retains edited recommendation text until it is undone or replaced with the prior value', async () => {
  const { run, edit } = await editor()
  edit({ notes:'手写草稿' })
  await run('suggest')
  edit({ notes:proposed.notes }, true)
  edit({ notes:proposed.notes + '，精简背景。' })
  expect(await run('preview')).toMatchObject({ recommended:true, recommendation_stamp:'scene-review' })
  edit({ notes:'手写草稿' })
  expect(await run('save')).toMatchObject({ recommended:false, values:{ notes:'手写草稿' } })
})

it('does not carry an adoption into a different writing scene', async () => {
  const { result, run, edit, rest } = await editor()
  await run('suggest')
  edit({ length:proposed.length }, true)
  edit({ scene:'日常记录' })
  expect(result.current.sceneConflict).toBe(true)
  await run('save')
  await run('preview')
  await run('suggest')
  expect(rest).toHaveBeenCalledTimes(2)
  expect(result.current.error).toContain('场景')
  edit({ scene:values.scene })
  expect(result.current.sceneConflict).toBe(false)
  expect(await run('save')).toMatchObject({ recommended:true, recommended_fields:['length'] })
})
