import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { AttentionPage } from './attention-page'
import { CarryoverLink } from './carryover-inbox'
import { $assistantRequest, $loginRequest } from './login-state'
import { $showOperationsBrowser } from './state'
import type { Guest } from './types'
import { usePlatformLogin } from './use-platform-login'
import { WebAssistant } from './web-automation/panel'
import { $workspaces, ownerKey, type WorkspaceCatalog } from './workspace-state'

const site = 'manual-' + 'c'.repeat(32)
const owner = { ...host.state.requestOwner.get(), account_id: 'desk' }
const home = 'https://tea.example/'
const scope = { business_id: 'tea', topic_id: 'green' }
const day = '2026-12-25'
const counts = { total: 1, oldest_day: '2026-12-17' }
const row = { ...counts, site, name: '茶站' }
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))

function switchTo(topic: string) {
  const catalog = {
    accounts: [{ id: 'desk', manual_platforms: [{ id: site, name: '茶站', url: home }] }],
    businesses: [{ id: 'tea', account: 'desk', archived: 0, paused: 0 }],
    topics: [{ id: topic, business_id: 'tea', archived: 0 }],
    current_business_id: 'tea', run_epoch: 5
  } as WorkspaceCatalog

  $workspaces.set({ [ownerKey(owner)]: { selected: { ...scope, topic_id: topic }, catalog } })
}

function view(sites = [row], evidence = false) {
  switchTo('green')
  let actor = 'operator'
  let resolved = false
  let lose = false
  const issued = Math.floor(Date.now() / 1000)
  const requests: Record<string, unknown>[] = []
  const openManual = vi.fn()
  const acquire = vi.fn(async () => true)
  const inspect = vi.fn(async () => ({ actor, documentTime: 8 }))
  const guest = Object.assign(render(<div />).container, { getURL: () => home, executeJavaScript: inspect }) as unknown as Guest

  function evidenceResult(body: Record<string, unknown>) {
    if (body.action === 'review_discrepancy') {
      resolved = body.choice === 'ack'

      if (lose) {throw Error('lost-receipt')}
    }

    const event = {
      number: 2, state: 'changed', latest: 'matched', training: false, started: '2026-12-15T08:00:00Z',
      observed_at: '2026-12-17T08:00:00Z', latest_at: '2026-12-23T02:00:00Z',
      reviewed_at: resolved ? '2026-12-25T02:00:00Z' : null, review: (resolved ? 'c' : 'd').repeat(64)
    }

    return { issued, page: 1, pages: 1, total: 1, pending: resolved ? 0 : 1, pending_only: body.pending_only,
      recorded: body.choice, items: body.pending_only && resolved ? [] : [event] }
  }

  const rest = vi.fn(async (path: string, options?: { body: Record<string, unknown> }) => {
    if (path.startsWith('/attention/carryover?')) {
      const drafts = evidence ? { ...counts, differences: 1, sites: [{ ...row, differences: 1 }] } : { ...counts, sites }

      return { scope, day, items: [], next: null, total: 0, drafts: resolved ? undefined : drafts }
    }

    if (path.startsWith('/policy?')) {return { version: 2 }}

    if (path.startsWith('/worker/web-check?')) {
      return { generation: 3, draft_lesson: 1, draft_history: 1, draft_review: 1, draft_library: 1, draft_evidence: evidence ? 1 : undefined }
    }

    expect(path).toContain('/worker/draft-lesson?business_id=tea&topic_id=green')
    const body = options!.body
    requests.push(body)

    if (body.action === 'library') {return { issued, items: [] }}

    if (body.action === 'discrepancies' || body.action === 'review_discrepancy') {
      return evidenceResult(body)
    }

    if (body.action === 'review_fill') {
      resolved = body.choice === 'draft'

      if (lose) {throw Error('lost-receipt')}
    }

    const entry = { transfer: 'uncertain', training: true, started: '2026-12-17T07:14:03Z', public_check: null }
    const saved = { choices: { reopen: 'e'.repeat(64) }, resolution: 'draft', reviewed_at: '2026-12-25T04:07:00Z' }
    const pending = { choices: { draft: 'a'.repeat(64), public: 'b'.repeat(64), handled: 'c'.repeat(64) } }

    return {
      issued, page: 1, pages: 1, total: 1, uncertain: 1, pending: resolved ? 0 : 1,
      pending_only: body.pending_only, uncertain_only: body.uncertain_only, recorded: body.choice,
      items: resolved && body.pending_only ? [] : [{ ...entry, ...(resolved ? saved : pending) }]
    }
  })

  const ctx = { rest, storage: { get: (_: string, fallback: unknown) => fallback, set: vi.fn() } } as unknown as PluginContext

  function Desk() {
    usePlatformLogin({ openManual, openPage: vi.fn(), owner, worker: 'worker', takeOver: vi.fn() })

    return <WebAssistant acquire={acquire} ctx={ctx} guest={guest} home={home} owner={owner} release={vi.fn()}
      site={site} visible worker="worker" />
  }

  render(<MemoryRouter initialEntries={['/cron?tab=history&historyView=operations.unverified&carryover=' + day + '&business_id=tea&topic_id=green']}>
    <AttentionPage ctx={ctx} kind="unverified" />
    <Desk />
  </MemoryRouter>)

  return { requests, acquire, openManual, change: () => { actor = 'other' }, lose: () => { lose = true } }
}

afterEach(() => {
  cleanup()
  $workspaces.set({})
  $assistantRequest.set(null)
  $loginRequest.set(null)
  $showOperationsBrowser.set(false)
  vi.restoreAllMocks()
})

async function select() {
  await click('打开本站草稿助手')
  await click('接管并管理草稿规则')
  await click('查看填写记录')
  await click('只看待核对')
  fireEvent.click(await screen.findByText('登记人工核对'))
  await click('已在草稿箱找到')
}

it('跨日清单仅按用户要求打开原网站，不自动接管，核对和撤销均需要单独确认', async () => {
  const ctx = view()
  await screen.findByText('跨日待核对（1）')
  expect(screen.queryByText(/此前运营日没有/)).toBeNull()
  expect(ctx.openManual).not.toHaveBeenCalled()
  await click('打开本站草稿助手')
  await screen.findByText('接管并管理草稿规则')
  expect(ctx.openManual).toHaveBeenCalledWith(site, true)
  expect(ctx.acquire).not.toHaveBeenCalled()
  expect(ctx.requests).toHaveLength(0)
  await click('接管并管理草稿规则')
  await click('查看填写记录')
  await click('只看待核对')
  fireEvent.click(await screen.findByText('登记人工核对'))
  await click('已在草稿箱找到')
  await click('取消')
  expect(ctx.requests.map(r => r.action)).toEqual(['library', 'history', 'history'])
  await click('已在草稿箱找到')
  await click('确认登记核对')
  await screen.findByText('没有待核对的填写记录。')
  await screen.findByText('跨日待核对（0）')
  expect(ctx.requests.at(-1)).toMatchObject({ action: 'review_fill', choice: 'draft', position: 0, review: 'a'.repeat(64) })
  await click('查看全部记录')
  await screen.findByText(/人工核对 · 已在草稿箱找到/)
  await click('撤销核对')
  await click('确认撤销核对')
  await screen.findByText('已恢复待核对。')
  await screen.findByText('跨日待核对（1）')
  expect(ctx.requests.at(-1)).toMatchObject({ action: 'review_fill', choice: 'reopen', review: 'e'.repeat(64) })
  expect(JSON.stringify(ctx.requests)).not.toMatch(/tea.example|operator|attempt|ticket|effect/)
})

it.each(['change', 'lose'] as const)('换号或回执丢失时不重复登记 %s', async reason => {
  const ctx = view()
  await select()
  ctx[reason]()
  await click('确认登记核对')
  await screen.findByRole('alert')
  await waitFor(() => expect(ctx.requests.filter(r => r.action === 'review_fill')).toHaveLength(reason === 'change' ? 0 : 1))
  expect(screen.queryByText('撤销核对')).toBeNull()
})

it('切换主题后清单不再打开其他主题的网站', async () => {
  const ctx = view()
  await screen.findByText('打开本站草稿助手')
  act(() => switchTo('other'))
  expect(screen.queryByText('打开本站草稿助手')).toBeNull()
  expect(ctx.openManual).not.toHaveBeenCalled()
})

it('拒绝重复站点和错误计数，汇总取各类最早日期', async () => {
  view([row, row])
  await screen.findByRole('alert')
  expect(screen.queryByText('打开本站草稿助手')).toBeNull()
  render(<CarryoverLink go={vi.fn()} summary={{ count: 2, publications: 1, interactions: 1, day, oldest_day: '2026-12-23', drafts: counts }} />)
  expect(screen.getByText(/跨日待核对 3 条.*网页草稿 1.*最早 2026-12-17/)).toBeTruthy()
})

async function openDifference() {
  await screen.findByText(/含公开页差异 1 条/)
  await click('打开本站草稿助手')
  await click('接管并管理草稿规则')
  await click('查看公开页差异')
  await screen.findByText(/原公开地址的标题或正文已变化/)
  await screen.findByText(/最近观察.*标题、正文、署名均一致/)
  await click('标记差异已核对')
}

it('网页变化按首次差异和最近观察展示，独立核对或撤销后更新跨日清单', async () => {
  const ctx = view(undefined, true)
  await openDifference()
  await click('取消')
  expect(ctx.requests.map(body => body.action)).toEqual(['library', 'discrepancies'])
  await click('标记差异已核对')
  await click('确认已核对差异')
  await screen.findByText('没有待核对的公开页差异。')
  await screen.findByText('跨日待核对（0）')
  expect(ctx.requests.at(-1)).toMatchObject({ position: 0, review: 'd'.repeat(64), choice: 'ack' })
  await click('查看全部差异')
  await click('撤销差异核对')
  await click('确认撤销差异核对')
  await screen.findByText('已恢复差异待核对。')
  await screen.findByText('跨日待核对（1）')
  expect(ctx.requests.at(-1)).toMatchObject({ position: 0, review: 'c'.repeat(64), choice: 'reopen' })
  expect(ctx.requests.every(body => ['library', 'discrepancies', 'review_discrepancy'].includes(String(body.action)))).toBe(true)
})

it.each(['change', 'lose'] as const)('公开页差异换号或回执丢失只重新读取 %s', async mode => {
  const ctx = view(undefined, true)
  await openDifference()
  ctx[mode]()
  await click('确认已核对差异')
  await screen.findByRole('alert')
  expect(ctx.requests.filter(body => body.action === 'review_discrepancy')).toHaveLength(mode === 'change' ? 0 : 1)
  expect(screen.queryByText('撤销差异核对')).toBeNull()
})

it('旧后台不提供差异核对入口', async () => {
  view()
  await click('打开本站草稿助手')
  await click('接管并管理草稿规则')
  await screen.findByText('查看填写记录')
  expect(screen.queryByText('查看公开页差异')).toBeNull()
})
