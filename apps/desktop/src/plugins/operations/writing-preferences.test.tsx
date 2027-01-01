import { type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeAll, expect, it, vi } from 'vitest'

import { DailyWork } from './daily-work'
import { $workspaceDirty } from './workspace-state'
import { WritingPreferences } from './writing-preferences'

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false
  Element.prototype.setPointerCapture ??= () => undefined
  Element.prototype.releasePointerCapture ??= () => undefined
  Element.prototype.scrollIntoView ??= () => undefined
})
afterEach(() => {
  cleanup()
  $workspaceDirty.set({})
})

const values = { voice: '日常分享', length: '灵活', headline: '自然表达', visual: '跟随计划', notes: '', avoid: '' }

const data = {
  platform: 'xiaohongshu',
  platforms: { xiaohongshu: '小红书', zhihu: '知乎' },
  active: true,
  revision: 1,
  stamp: 'bound',
  topic: '宠物日常',
  audience: '养狗家庭',
  plan_style: '随意',
  values,
  choices: {
    voice: ['日常分享', '专业务实'],
    length: ['灵活', '简短几句'],
    headline: ['自然表达'],
    visual: ['跟随计划']
  },
  history: [{ revision: 0, values: { ...values, voice: '专业务实' }, reason: '初始设置' }],
  suggestions: [{ id: 'one', evidence: '最近 3 篇都缩短了正文', changes: { length: '简短几句' } }]
}

const ctx = (rest: ReturnType<typeof vi.fn>) => ({ rest }) as unknown as PluginContext

it('previews a recommended style without saving until explicit approval', async () => {
  const proposed = { ...values, length: '简短几句' }

  const rest = vi
    .fn()
    .mockResolvedValueOnce(data)
    .mockResolvedValueOnce({ values: proposed, reason: '适合随手记录', basis: { 平台研究: 2 } })
    .mockResolvedValueOnce({ title: '耳朵立起来了', body: '还有一只没睡醒。' })
    .mockResolvedValueOnce({ ...data, revision: 2, values: proposed })

  render(
    <MemoryRouter initialEntries={['/operator?view=writing']}>
      <DailyWork ctx={ctx(rest)} />
    </MemoryRouter>
  )
  await screen.findByText('宠物日常')
  expect(rest).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByText('AI 推荐'))
  await screen.findByText('适合随手记录')
  expect(screen.getByText('简短几句').getAttribute('aria-pressed')).toBe('false')
  fireEvent.click(screen.getByRole('button', { name: '采纳篇幅' }))
  expect(screen.getByText('简短几句').getAttribute('aria-pressed')).toBe('true')
  fireEvent.change(screen.getByLabelText('试写素材'), { target: { value: '小狗一只耳朵立着' } })
  fireEvent.click(screen.getByRole('button', { name: '试写' }))
  await screen.findByText('还有一只没睡醒。')
  expect(rest.mock.calls[2][1].body).toMatchObject({ mode: 'preview', seed: '小狗一只耳朵立着', values: proposed })
  expect(rest.mock.calls.some(([, opts]) => opts?.method === 'PUT')).toBe(false)
  fireEvent.click(screen.getByText('保存偏好'))
  await screen.findByText('已保存，下一篇生效')
  expect(rest.mock.calls[3][1]).toMatchObject({
    method: 'PUT',
    body: { stamp: 'bound', platform: 'xiaohongshu', values: proposed }
  })
})

it('selects a reference and previews a specific scene without overriding the saved writing style', async () => {
  const entry = { id: 'a', title: '晒太阳', scene: '日常记录', text_key: 'original', length: 52 }

  const listed = {
    ...data,
    articles: [entry],
    feedback: {},
    scenes: { 日常记录: '从生活细节写起' },
    values: { ...values, scene: '自动判断' }
  }

  const rest = vi
    .fn()
    .mockResolvedValueOnce(listed)
    .mockResolvedValueOnce({ ...listed, stamp: 'new', feedback: { a: { rating: 'reference' } } })
    .mockResolvedValueOnce({ title: '太阳出来了', body: '它又跑到窗台上了。' })

  render(<WritingPreferences ctx={ctx(rest)} />)
  fireEvent.click(await screen.findByText('从作品中选'))
  fireEvent.click(await screen.findByText('设为范文'))
  await screen.findByText('移除范文')
  expect(rest.mock.calls[1][1].body).toMatchObject({
    action: 'feedback',
    rating: 'reference',
    article: 'a',
    text_key: 'original'
  })
  fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })
  fireEvent.keyDown(screen.getByRole('combobox', { name: '写作场景' }), { key: 'ArrowDown' })
  fireEvent.click(await screen.findByRole('option', { name: '日常记录' }))
  fireEvent.click(screen.getByRole('button', { name: '试写' }))
  await screen.findByText('它又跑到窗台上了。')
  expect(rest.mock.calls[2][1].body).toMatchObject({ mode: 'preview', stamp: 'new', values: { scene: '日常记录' } })
})

it('keeps edits on conflicts and allows explicitly discarding them', async () => {
  const rest = vi.fn().mockResolvedValueOnce(data).mockRejectedValueOnce(new Error('409: {"detail":"主题已切换"}'))
  render(<WritingPreferences ctx={ctx(rest)} />)
  fireEvent.change(await screen.findByLabelText('避免使用'), { target: { value: '家人们' } })
  fireEvent.click(screen.getByText('保存偏好'))
  await screen.findByText('主题已切换')
  expect((screen.getByLabelText('避免使用') as HTMLInputElement).value).toBe('家人们')
  fireEvent.click(screen.getByText('撤销修改'))
  expect((screen.getByLabelText('避免使用') as HTMLInputElement).value).toBe('')
})

it('saves only the selected suggestion and restores the selected historical version', async () => {
  const rest = vi
    .fn()
    .mockResolvedValueOnce(data)
    .mockResolvedValueOnce({ ...data, revision: 2, stamp: 'new', suggestions: [] })
    .mockResolvedValueOnce({ ...data, revision: 3, values: data.history[0].values })

  render(<WritingPreferences ctx={ctx(rest)} />)
  fireEvent.click(await screen.findByText('采纳并保存'))
  await screen.findByText('V2')
  expect(rest.mock.calls[1][1].body).toMatchObject({ action: 'accept', suggestion: 'one' })
  fireEvent.click(screen.getByText('历史版本'))
  fireEvent.click(await screen.findByText(/初始设置/))
  fireEvent.click(screen.getByText('恢复所选版本'))
  await waitFor(() =>
    expect(rest.mock.calls[2][1].body).toMatchObject({ stamp: 'new', action: 'restore', revision: 0 })
  )
  await screen.findByText('V3')
})

it('loads the selected platform separately and drops the previous preview', async () => {
  const rest = vi
    .fn()
    .mockResolvedValueOnce(data)
    .mockResolvedValueOnce({ title: '上一个平台', body: '只在小红书预览' })
    .mockResolvedValueOnce({ ...data, platform: 'zhihu', values: { ...values, voice: '专业务实' } })

  render(<WritingPreferences ctx={ctx(rest)} />)
  fireEvent.click(await screen.findByRole('button', { name: '试写' }))
  await screen.findByText('只在小红书预览')
  fireEvent.keyDown(screen.getByRole('combobox', { name: '创作平台' }), { key: 'ArrowDown' })
  fireEvent.click(await screen.findByRole('option', { name: '知乎' }))
  await waitFor(() => expect(rest).toHaveBeenLastCalledWith('/writing-preferences?platform=zhihu'))
  expect((await screen.findByText('专业务实')).getAttribute('aria-pressed')).toBe('true')
  expect(screen.queryByText('只在小红书预览')).toBeNull()
})

it('在创作偏好中显示文章评分和理由频次，并可撤销已保存的评分', async () => {
  const listed = {
    ...data,
    articles: [{ id: 'memo', title: '窗台的早晨', text_key: 'text', revision: 'rev' }],
    feedback: {},
    score_options: [{ keep: 'natural', change: 'robotic', positive: '口吻自然', negative: '像 AI 写的' }],
    scores: { memo: { score: 4, tags: ['natural'], note: '这个开头很好' } },
    score_summary: { count: 1, average: 4, keep: [{ label: '口吻自然', count: 1 }], change: [], sample_size: 12 }
  }

  const rest = vi
    .fn()
    .mockResolvedValueOnce(listed)
    .mockResolvedValueOnce({
      ...listed,
      scores: {},
      score_summary: { ...listed.score_summary, count: 0, average: null, keep: [] }
    })

  render(<WritingPreferences ctx={ctx(rest)} />)
  await screen.findByText('1 篇 · 平均 4.0 / 5')
  expect(screen.getByText(/口吻自然 × 1/)).toBeTruthy()
  fireEvent.click(screen.getByText('查看和修改评分'))
  fireEvent.click(screen.getByText('修改评分'))
  fireEvent.click(screen.getByText('撤销评分'))
  await screen.findByText('还没有评分')
  expect(rest.mock.calls.at(-1)?.[1].body).toMatchObject({
    article: 'memo',
    score: null,
    content_revision: 'rev',
    action: 'score'
  })
})

it('逐篇核对采用依据，暂停和恢复只修改这份样本的使用状态', async () => {
  const work = { key: 'sample', scene: '日常记录', title: '小手放得很整齐', included: true, adopted: true,
    parts: ['标题'], verified: true, direction: '换个角度' }

  const first = { ...data, outcomes: { items: [work], declined: 2, stamp: 'evidence-1' },
    suggestions: [{ ...data.suggestions[0], sources: [work.title] }] }

  const paused = { ...first, outcomes: { ...first.outcomes, stamp: 'evidence-2', items: [{ ...work, included: false }] }, suggestions: [] }
  const rest = vi.fn().mockResolvedValueOnce(first).mockResolvedValueOnce(paused).mockResolvedValueOnce(first)

  render(<WritingPreferences ctx={ctx(rest)} />)
  fireEvent.click(await screen.findByText(/改稿与采用记录/))
  expect(screen.getByText('只改标题')).toBeTruthy()
  expect(screen.getByText('人工审核采用')).toBeTruthy()
  expect(screen.getByText('已核实发布')).toBeTruthy()
  expect(screen.getByText(/暂不发 2 篇/)).toBeTruthy()
  expect(screen.getByText(/本人选题反馈 · 换个角度/)).toBeTruthy()
  expect(screen.getByText('查看支持这条建议的作品')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '暂停参考 · ' + work.title }))
  const restore = await screen.findByRole('button', { name: '恢复参考 · ' + work.title })
  expect(screen.queryByText('采纳并保存')).toBeNull()
  expect(rest.mock.calls[1][1]).toMatchObject({
    method: 'PUT', body: { action: 'outcome', sample: work.key, included: false, outcome_stamp: 'evidence-1' }
  })
  fireEvent.click(restore)
  await screen.findByText('采纳并保存')
  expect(rest.mock.calls[2][1].body).toMatchObject({ action: 'outcome', included: true, outcome_stamp: 'evidence-2' })
  expect(rest.mock.calls.every(([url]) => !url.includes('generate'))).toBe(true)
})
