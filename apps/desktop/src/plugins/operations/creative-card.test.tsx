import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { collectionScript } from './collection-page'
import { CreativeRecord } from './creative-card'
import { TopicsPanel } from './topics-panel'
import { Coach } from './training/coach'
import type { Room, Session } from './training/types'
import { WritingPreferences } from './writing-preferences'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  globalThis.document.body.replaceChildren()
})

it('allows explicit before and after examples and a scoped dislike without automatically learning a manual edit', async () => {
  const run = vi.fn(async () => true)
  const room = { data: { active: true, platform: 'xiaohongshu', creative_edits: [], rules: [], stats: { problems: [] } }, run } as unknown as Room
  const row = { id: 'old', parent: '', title: '随手记', body: '真的太可爱了', kind: 'AI', at: '' }
  const edited = { ...row, id: 'new', parent: 'old', body: '它把手藏哪去了', kind: '手改' }
  const item = { scene: '趣事分享', mode: '自由试写', versions: [row, edited] } as Session
  render(<Coach room={room} target={{ item, row: edited }} />)
  fireEvent.click(screen.getByText(/我的修改示范/))
  fireEvent.click(screen.getByText('带入这次手改'))
  expect(screen.getByDisplayValue(row.body)).toBeTruthy()
  expect(screen.getByDisplayValue(edited.body)).toBeTruthy()
  expect(run).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('确认加入示范'))
  expect(run).toHaveBeenCalledWith('creative_edit', { scene: item.scene, before: row.body, after: edited.body })
  await waitFor(() => expect((screen.getByLabelText('原句') as HTMLInputElement).value).toBe(''))
  fireEvent.change(screen.getByLabelText('原句'), { target: { value: '建议收藏' } })
  fireEvent.click(screen.getByRole('checkbox', { name: '我不喜欢这种表达' }))
  fireEvent.click(screen.getByText('确认以后避免'))
  await waitFor(() => expect(run).toHaveBeenLastCalledWith('creative_edit', {
    scene: item.scene, before: '建议收藏', after: '', avoid_only: true
  }))
})

const card = {
  version: 1, mode: 'peer', scene: '趣事分享', intent: '留白', focus: '喝水姿势', need: '实拍', missing: '请确认自有实拍',
  avoid: '不要科普', route: 'light', technique: '反差', primary_title: '站得真直', revision: 'r1', limit: 0, asset_id: '', observation: ''
}

it('requires an explicit observation and a selected personal photo to lock a photo brief', async () => {
  const candidate = { title: '姿势很标准', reason: '趣事', source_ids: ['s'], creative_brief: card }

  const rest = vi.fn(async (path: string) => path === '/topics' ? {
    version: 7, brief_id: 'b', creative_stamp: 'stamp', creative_assets: [{ id: 'mine', name: '我的照片' }], candidates: [candidate]
  } : candidate)

  render(<TopicsPanel ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByText(/创作卡 · 趣事分享/))
  const lock = screen.getByRole('button', { name: '锁定本篇创作卡' })
  expect(lock.hasAttribute('disabled')).toBe(true)
  fireEvent.change(screen.getByLabelText('个人素材'), { target: { value: 'mine' } })
  fireEvent.change(screen.getByLabelText('真实观察与画面'), { target: { value: '前爪并拢' } })
  expect(lock.hasAttribute('disabled')).toBe(true)
  fireEvent.click(screen.getByRole('checkbox', { name: /观察属实/ }))
  fireEvent.click(lock)
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/topics/select', {
    method: 'POST', body: expect.objectContaining({ creative_stamp: 'stamp', candidate_index: 0,
      creative: expect.objectContaining({ confirmed: true, asset_id: 'mine', observation: '前爪并拢' }) })
  }))
  expect(rest.mock.calls.every(([name]) => name.startsWith('/topics'))).toBe(true)
})

it('shows a rejected creative check and excluded suggestions without claiming approval', () => {
  render(<CreativeRecord excluded={['不混用求助句式']} previous={{ title: '原来想问', body: '一天喝多少水？' }}
    quality={{ creative_check: { consistent: false, reason: '把笑点写成了教程' } }} topic={{ creative_brief: card }} />)
  fireEvent.click(screen.getByText('运营研究应用记录'))
  expect(screen.getByText(/把笑点写成了教程/)).toBeTruthy()
  expect(screen.getByText('需核对')).toBeTruthy()
  expect(screen.getByText('不混用求助句式')).toBeTruthy()
  fireEvent.click(screen.getByText('对照上次修改前的文案'))
  expect(screen.getByText('一天喝多少水？')).toBeTruthy()
})

it('opens the selected version of the card after refresh and asks for renewed confirmation', async () => {
  const topic = { title: '最初题目', reason: '趣事', source_ids: ['s'], creative_brief: card }

  const selected = { ...topic, title: '改过的选题', brief_id: 'b', candidate_index: 0,
    creative_brief: { ...card, observation: '爪子扶瓶', asset_id: 'old-photo', revision: 'r2', missing: '' } }

  const rest = vi.fn(async () => ({ version: 7, brief_id: 'b', creative_stamp: 'stamp', creative_assets: [], candidates: [topic], selected }))
  render(<TopicsPanel ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByText(/创作卡 · 趣事分享/))
  expect(screen.getByDisplayValue('改过的选题')).toBeTruthy()
  expect(screen.getByDisplayValue('爪子扶瓶')).toBeTruthy()
  expect(screen.getByRole('alert').textContent).toContain('原配图不可用')
  expect(screen.getByRole('button', { name: '锁定本篇创作卡' }).hasAttribute('disabled')).toBe(true)
})

it('only fetches the bound local research source on demand and surfaces a withdrawn source', async () => {
  const rest = vi.fn(async () => { throw Error('主参考已撤回') })
  const topic = { creative_brief: { ...card, primary_id: 'saved:research', rhythm: '一行一停', image_role: '照片给线索，文字收尾' } }
  const ctx = { rest } as unknown as PluginContext
  const { rerender } = render(<CreativeRecord ctx={ctx} quality={{}} topic={topic} unavailable="该资料已移除" />)
  fireEvent.click(screen.getByText('运营研究应用记录'))
  expect(screen.getByText('该资料已移除')).toBeTruthy()
  expect(screen.getByText(/节奏与留白：一行一停/)).toBeTruthy()
  expect(screen.getByText(/图文分工：照片给线索/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: '查看主参考与来源链接' })).toBeNull()
  rerender(<CreativeRecord ctx={ctx} quality={{}} topic={topic} />)
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '查看主参考与来源链接' }))
  expect((await screen.findByRole('alert')).textContent).toContain('主参考已撤回')
  expect(rest).toHaveBeenCalledWith('/sources/saved%3Aresearch')
  expect(rest).toHaveBeenCalledTimes(1)
})

it('keeps study image requests off unless both switches are chosen and saved', async () => {
  const values = { voice: '日常分享', length: '灵活', headline: '自然表达', visual: '跟随计划', notes: '', avoid: '' }

  const creation = { mode: 'legacy', ratios: { 日常记录: 30, 趣事分享: 25, 互动求助: 25, 经验分享: 15, 知识科普: 5, 产品介绍: 0 },
    persona: '', avoid: '', background: '', limit: 0, study_images: false, vision: false }

  const rest = vi.fn(async () => ({
    platform: 'xiaohongshu', platforms: { xiaohongshu: '小红书' }, active: true, revision: 1, stamp: 'stamp', values, creation, suggest_peer: true,
    choices: { voice: ['日常分享'], length: ['灵活'], headline: ['自然表达'], visual: ['跟随计划'] }, history: [], suggestions: []
  }))

  render(<WritingPreferences ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(await screen.findByText(/创作策略 ·/))
  expect((screen.getByLabelText('创作依据') as HTMLSelectElement).value).toBe('peer')
  expect(screen.getByText(/保存前仍沿用现有写法/)).toBeTruthy()
  fireEvent.click(screen.getByText(/高级设置 · 真实背景/))
  const external = screen.getByRole('checkbox', { name: /发送给配置的视觉模型/ })
  expect(external.hasAttribute('disabled')).toBe(true)
  fireEvent.click(screen.getByRole('checkbox', { name: /允许研究公开静态配图/ }))
  expect(external.getAttribute('aria-checked')).toBe('false')
  fireEvent.click(external)
  fireEvent.click(screen.getByRole('button', { name: '偏专业' }))
  expect((screen.getByLabelText('创作依据') as HTMLSelectElement).value).toBe('peer')
  expect(rest).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button', { name: '保存创作策略' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/writing-preferences', expect.objectContaining({
    method: 'PUT', body: expect.objectContaining({ stamp: 'stamp', action: 'creation', creation: expect.objectContaining({
      mode: 'peer', study_images: true, vision: true
    }) })
  })))
})

it('the serialized note reader returns only up to two public content images with explicit permission', () => {
  const target = 'https://www.xiaohongshu.com/explore/' + 'a'.repeat(24)
  vi.stubGlobal('location', new URL(target))
  globalThis.document.body.innerHTML = `<main id="noteContainer"><div id="detail-desc">测试</div>
    <div class="swiper-slide"><img src="https://img.xhscdn.com/test">
      <img src="https://img.xhscdn.com/token?key=secret"><img src="https://other.example/test">
      <div class="comments-container"><img src="https://img.xhscdn.com/private"></div>
      <img src="https://img.xhscdn.com/second"><img src="https://img.xhscdn.com/third"></div></main>`
  const read = (peer: boolean, studyImages: boolean) => new Function('return ' + collectionScript({ target, limit: 1, peer, studyImages }))()
  expect(read(true, false).peer_images).toBeUndefined()
  expect(read(false, true).peer_images).toBeUndefined()
  expect(read(true, true).peer_images).toEqual(['https://img.xhscdn.com/test', 'https://img.xhscdn.com/second'])
})

it.each([true, false])('explains missing research without triggering collection when enabled is %s', async enabled => {
  const rest = vi.fn(async () => ({ version: 7, candidates: [], creative_stamp: 's', study_enabled: enabled }))
  render(<TopicsPanel ctx={{ rest } as unknown as PluginContext} />)
  expect(await screen.findByText(enabled ? '去今日任务运行研究' : '去计划设置')).toBeTruthy()
  expect(screen.getByRole('button', { name: '另选依据' })).toBeTruthy()
  expect(rest).toHaveBeenCalledTimes(1)
  expect(rest).toHaveBeenCalledWith('/topics')
})

it('没有可写候选时显示缺口，允许用户保留本轮跳过的题且不触发生成', async () => {
  const sharing = {
    state: '本轮跳过', decision: '本轮跳过', detail: '同一个食盆如何区分食量',
    reason: '同一批素材已有重复的表达角度。', form: '真问题', material: '独立事实资料', gap: '', kept: false
  }

  const skipped = {
    title: '吃了多少', source_ids: ['s'], manual_only: true,
    creative_brief: { ...card, sharing, scene: '互动求助', need: '无需补充', missing: '', revision: 'card2' }
  }

  const candidates = [
    { title: '缺实拍', source_ids: ['s'], creative_brief: card },
    skipped,
    { title: '旧版选题', source_ids: ['s'], creative_brief: { ...card, missing: '', need: '无需补充' } }
  ]

  let selected: typeof skipped & { candidate_index: number; brief_id: string } | undefined

  const rest = vi.fn(async (path: string, options?: { body?: Record<string, unknown> }) => {
    if (path === '/topics/select') {
      expect(options?.body?.candidate_index).toBe(1)
      selected = {
        ...skipped, candidate_index: 1, brief_id: 'b',
        creative_brief: { ...skipped.creative_brief, revision: 'kept', sharing: { ...sharing, kept: true, state: '可写' } }
      }

      return selected
    }

    return { version: 7, brief_id: 'b', creative_stamp: 'stamp', candidates, selected }
  })

  render(<TopicsPanel ctx={{ rest } as unknown as PluginContext} />)
  expect(await screen.findByText('可自动写 0 题')).toBeTruthy()
  expect(screen.getByText('待本人判断 1 题')).toBeTruthy()
  expect(screen.getByText('待补素材 1 题')).toBeTruthy()
  expect(screen.getByText('本轮跳过 1 题')).toBeTruthy()
  expect(screen.getByText('尚未确定')).toBeTruthy()
  expect(screen.getByText('建议形式 · 真问题')).toBeTruthy()
  fireEvent.click(screen.getByText(/创作卡 · 互动求助/))
  fireEvent.click(screen.getByRole('button', { name: '恢复并锁定本篇' }))
  expect(await screen.findByText('用户已指定')).toBeTruthy()
  expect(screen.getByText(/本人已选用/)).toBeTruthy()
  expect(rest.mock.calls.every(([path]) => ['/topics', '/topics/select'].includes(path))).toBe(true)
})
