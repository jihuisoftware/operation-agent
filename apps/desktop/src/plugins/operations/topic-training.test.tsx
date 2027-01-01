import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { SectionPage } from './section-page'
import { TopicsPanel } from './topics-panel'
import { $workspaces, ownerKey } from './workspace-state'

const reference = { brief_id: 'today-edition', candidate_index: 0, review: 'a'.repeat(64) }
const title = '老街早茶怎么选'
const scope = { business_id: 'shop', topic_id: 'walk' }
const owner = () => ownerKey(host.state.requestOwner.get())
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))

afterEach(() => {
  cleanup()
  $workspaces.set({})
  vi.restoreAllMocks()
})

function setup(count = 2, locked = false, gallery = false) {
  $workspaces.set({ [owner()]: { selected: scope } })
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})

  const trial = locked ? { ...reference, card_revision: 'card-version' } : reference

  const card = locked ? {
    primary_id: 'origin-0', scene: '趣事分享', intent: '分享瞬间', focus: '两只小爪子', limit: 45,
    observation: '喝水时两只前爪并拢', asset_id: 'chosen'
  } : undefined

  const items = Array.from({ length: count }, (_, i) => ({
    id: 'origin-' + i, day: '2026-12-26', title: '实地访谈' + i, site: 'walk.example',
    ticket: 'local-ticket-' + i, excerpt: locked ? '只借鉴写法：动作反差' : '这篇资料的正文节选' + i,
    role: locked ? 'inspiration' : undefined, shortened: i === 0
  }))

  const menu = {
    version: 7, day: '2026-12-26', scope_topic: '散步', brief_id: reference.brief_id,
    candidates: [{ title, reason: '从用户的烦恼出发', trial, source_ids: items.map(s => s.id) }],
    selected: { title: '正式写稿题目', reason: '', source_ids: [] }
  }

  const storage = {
    get: (key: string, fallback: unknown) => key.includes(':seed:') ? '先前的临时要求' : fallback,
    set: vi.fn(), remove: vi.fn()
  }

  const calls: { path: string; body: Record<string, unknown> }[] = []
  let wrong = false
  let incomplete = false
  let stale = false

  const rest = async (path: string, request?: { body?: Record<string, unknown> }) => {
    const url = new URL(path, 'https://desk.invalid')
    const body = request?.body ?? {}

    if (body.action || request?.body) {calls.push({ path: url.pathname, body })}

    if (url.pathname === '/topics') {
      return menu
    }

    if (url.pathname === '/topics/training') {
      if (stale) {throw Error('409: obsolete')}

      return { ...scope, reference: trial, title, card, items: wrong ? items.slice(1) : items }
    }

    const base = {
      active: true, topic: '散步', platform: body.platform, platforms: { xiaohongshu: '小红书', zhihu: '知乎' },
      scope: 'local', stamp: 'fresh', sessions: [], scenes: ['自动判断', '趣事分享'], tags: [], dimensions: ['标题'],
      rules: [], stats: { count: 0, first_count: 0, problems: [] }, topics: [], works: [],
      ...(gallery ? {
        image_limit: 18, images: [
          { id: 'chosen', name: '原实拍', edition: 'first' },
          { id: 'second', name: '第二张', edition: 'second-image' }
        ]
      } : { images: [{ id: 'chosen', name: '原实拍' }] })
    }

    if (url.pathname === '/writing-training/selection') {
      const wanted = body.selection as { id: string }[]

      const selected = items.filter(row => wanted.some(item => row.id === item.id)).map(
        ({ ticket: _, ...item }) => ({ ...item, signature: 'edition-' + item.id })
      )

      return { ...base, selection: selected, sources: selected, proposal: wrong ? undefined : { reference: trial, title, card } }
    }

    if (url.pathname === '/writing-training') {
      if (incomplete) {
        incomplete = false

        return { ...base, sources: [], stamp: 'retry', selected: '', notice: '试写未完成，请重试。' }
      }

      const draft = { id: 'private', parent: '', kind: 'AI', title: '一份试稿', body: '试稿的第一段', at: '2026-12-26T08:00:00Z' }

      return { ...base, stamp: 'saved', selected: draft.id, sources: [], notice: '已保存', sessions: [
        { id: 'test', card, seed: body.seed, mode: '自由试写', links: body.source_editions ?? {}, scene: '日常记录', updated: 1000,
          versions: body.action === 'submit_images' ? [{ ...draft, handoff: 'review' }] : [draft] }
      ] }
    }

    if (url.pathname.startsWith('/assets/')) {return { name: '实拍.png', data: 'AA==' }}
    throw Error('意外请求 ' + path)
  }

  const ctx = { rest, storage } as unknown as PluginContext
  const view = render(<TopicsPanel ctx={ctx} />)

  function open() {
    const path = navigate.mock.calls.at(-1)![0]
    expect(path).toContain('tab=training&materialSet=')
    expect(path).toContain('topic_id=walk')
    expect(path).not.toMatch(/origin-|today-edition|local-ticket|实地访谈|早茶|正文节选/)
    view.unmount()
    render(<MemoryRouter initialEntries={[path]}><SectionPage ctx={ctx} section="content" /></MemoryRouter>)
  }

  return { calls, navigate, storage, open, interrupt: () => {incomplete = true}, mismatch: () => {wrong = true}, fail: () => {stale = true} }
}

it('先看真实引用，再将题目和勾选资料带入独立试写，不替换生产题目或其他平台的要求', async () => {
  const f = setup()
  await screen.findByText('正式写稿题目')
  expect(f.calls).toEqual([])
  await click('查看依据并试写')
  await screen.findByText('这篇资料的正文节选0')
  expect(f.calls).toEqual([{ path: '/topics/training', body: reference }])
  fireEvent.click(screen.getByRole('checkbox', { name: '试写使用 实地访谈1' }))
  await click('带入训练室')
  f.open()
  const preview = within(await screen.findByRole('region', { name: '选题试写依据' }))
  expect(preview.getByText('这篇资料的正文节选0')).toBeTruthy()
  expect(preview.queryByText('这篇资料的正文节选1')).toBeNull()
  expect(screen.getByLabelText('试写要求')).toHaveProperty('value', title)
  expect(f.calls.at(-1)?.body).toEqual({ platform: 'xiaohongshu', proposal: reference,
    selection: [{ id: 'origin-0', ticket: 'local-ticket-0' }] })
  fireEvent.change(screen.getByLabelText('试写要求'), { target: { value: '写给上班族' } })
  fireEvent.change(screen.getByLabelText('训练平台'), { target: { value: 'zhihu' } })
  await waitFor(() => expect(f.calls.at(-1)?.body.platform).toEqual('zhihu'))
  expect(await screen.findByLabelText('试写要求')).toHaveProperty('value', title)
  fireEvent.change(screen.getByLabelText('训练平台'), { target: { value: 'xiaohongshu' } })
  await waitFor(() => expect(f.calls.at(-1)?.body.platform).toEqual('xiaohongshu'))
  expect(await screen.findByLabelText('试写要求')).toHaveProperty('value', '写给上班族')
  expect(f.calls.every(row => ['/topics/training', '/writing-training/selection'].includes(row.path))).toBe(true)
  expect(JSON.stringify(f.storage.set.mock.calls)).not.toMatch(/写给上班族|早茶|正文节选/)
  await click('开始试写')
  await waitFor(() => expect(f.calls.at(-1)?.body.action).toBe('topic_trial'))
  expect(f.calls.at(-1)?.body).toMatchObject({ proposal: reference, seed: '写给上班族',
    sources: ['origin-0'], source_editions: { 'origin-0': 'edition-origin-0' } })
  expect(JSON.stringify(f.calls.at(-1))).not.toMatch(/正文节选|先前的临时要求|local-ticket/)
})

it('十一条资料不擅自截取前十条，满额后可改选，取消不跳转', async () => {
  const f = setup(11)
  await click('查看依据并试写')
  await screen.findByText(/已勾选 0\/10/)
  expect(screen.getByText('带入训练室').closest('button')?.disabled).toBe(true)
  const rows = screen.getAllByRole('checkbox') as HTMLInputElement[]

  for (const item of rows.slice(0, 10)) {fireEvent.click(item)}
  expect(rows[10].disabled).toBe(true)
  fireEvent.click(rows[0])
  fireEvent.click(rows[10])
  expect(rows[10].checked).toBe(true)
  await click('取消')
  expect(f.navigate).not.toHaveBeenCalled()
  expect(f.calls).toHaveLength(1)
})

it.each(['mismatch', 'fail'] as const)('拒绝过期或不完整的依据预览 %s', async action => {
  const f = setup()
  f[action]()
  await click('查看依据并试写')
  await screen.findByRole('alert')
  expect(screen.getByText('带入训练室').closest('button')?.disabled).toBe(true)
  expect(f.navigate).not.toHaveBeenCalled()
})

it('切换主题会收起已读取的原文，不能再交接', async () => {
  const f = setup()
  await click('查看依据并试写')
  await screen.findByText('这篇资料的正文节选0')
  act(() => $workspaces.set({ [owner()]: { selected: { ...scope, topic_id: 'other' } } }))
  await screen.findByRole('alert')
  expect(screen.queryByText('这篇资料的正文节选0')).toBeNull()
  expect(f.navigate).not.toHaveBeenCalled()
})

it('训练后台降级或缺少核对信息时不回退到空白练习', async () => {
  const f = setup()
  await click('查看依据并试写')
  await screen.findByText('这篇资料的正文节选0')
  await click('带入训练室')
  f.mismatch()
  f.open()
  await screen.findByText('返回选题管理')
  expect(screen.queryByText('开始试写')).toBeNull()
  expect(f.calls).toHaveLength(2)
})

it('首次试写未完成后重新核对选材，手动重试不会变成无依据的普通试写', async () => {
  const f = setup()
  await click('查看依据并试写')
  await screen.findByText('这篇资料的正文节选0')
  await click('带入训练室')
  f.open()
  const seed = await screen.findByLabelText('试写要求')
  fireEvent.change(seed, { target: { value: '保留我的试写要求' } })
  await click('移除试写资料 实地访谈1')
  f.interrupt()
  await click('开始试写')
  await screen.findByText('试写未完成，请重试。')
  expect(f.calls.filter(r => r.path === '/writing-training')).toHaveLength(1)
  expect(f.calls.filter(r => r.path === '/writing-training/selection')).toHaveLength(2)
  expect(screen.getByLabelText('试写要求')).toHaveProperty('value', '保留我的试写要求')
  expect(screen.queryByRole('button', { name: '移除试写资料 实地访谈1' })).toBeNull()
  await click('开始试写')
  await waitFor(() => expect(f.calls.filter(r => r.path === '/writing-training')).toHaveLength(2))
  expect(f.calls.at(-1)?.body).toMatchObject({ action: 'topic_trial', proposal: reference, seed: '保留我的试写要求',
    sources: ['origin-0'], source_editions: { 'origin-0': 'edition-origin-0' } })
})

it('按创作卡试写时锁定引用、场景和实拍，不把同行原文或个人确认复制到请求', async () => {
  const f = setup(1, true)
  await click('查看依据并试写')
  const checkbox = await screen.findByRole<HTMLInputElement>('checkbox', { name: '试写使用 实地访谈0' })
  expect(checkbox.disabled && checkbox.checked).toBe(true)
  await click('带入训练室')
  f.open()
  const preview = within(await screen.findByRole('region', { name: '选题试写依据' }))
  expect(preview.getByText(/喝水时两只前爪并拢/)).toBeTruthy()
  expect(preview.queryByText('移除')).toBeNull()
  expect(screen.getByLabelText<HTMLSelectElement>('训练平台').disabled).toBe(true)
  expect(screen.getByLabelText<HTMLSelectElement>('写作场景').value).toBe('趣事分享')
  await click('开始试写')
  await click('送去审核')
  const image = screen.getByLabelText<HTMLSelectElement>(/授权封面/)
  expect(image.disabled).toBe(true)
  expect(image.value).toBe('chosen')
  expect(screen.getByText(/仅作写法参考 ·/)).toBeTruthy()
  expect(JSON.stringify(f.calls)).not.toMatch(/两只前爪并拢|动作反差/)
  expect(f.calls.at(-1)?.body).toMatchObject({ action: 'topic_trial', scene: '趣事分享' })
})

it('训练室按预览顺序送审，增图和调整封面后都要重新核对', async () => {
  const f = setup(1, true, true)
  await click('查看依据并试写')
  await click('带入训练室')
  f.open()
  await click('开始试写')
  await click('送去审核')
  const submit = await screen.findByRole<HTMLButtonElement>('button', { name: '确认提交待审核' })
  const check = screen.getByRole<HTMLInputElement>('checkbox', { name: /全部图片授权和排列顺序/ })
  expect(submit.disabled).toBe(true)
  fireEvent.click(check)
  expect(submit.disabled).toBe(false)
  fireEvent.change(screen.getByLabelText('添加已授权图片'), { target: { value: 'second' } })
  expect(check.checked).toBe(false)
  fireEvent.click(check)
  await click('前移')
  expect(check.checked).toBe(false)
  expect(submit.disabled).toBe(true)
  await click('查看第 2 张')
  expect(screen.getByRole<HTMLButtonElement>('button', { name: '移除这张' }).disabled).toBe(true)
  fireEvent.click(check)
  fireEvent.click(submit)
  expect(await screen.findByText('查看待审核稿')).toBeTruthy()
  const sent = f.calls.filter(call => call.body.action === 'submit_images')
  expect(sent).toHaveLength(1)
  expect(sent[0].body).toMatchObject({
    confirmed: true, version_id: 'private',
    images: [{ id: 'second', edition: 'second-image' }, { id: 'chosen', edition: 'first' }]
  })
  expect(sent[0].body).not.toHaveProperty('cover')
})
