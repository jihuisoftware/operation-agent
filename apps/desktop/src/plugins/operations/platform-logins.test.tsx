import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { $loginNavigation, $loginRequest, $loginWorker, type PlatformLogins } from './login-state'
import { PlatformLoginsPanel } from './platform-logins'

const owner = { connectionId: 'local', profile: 'one' }

const response: PlatformLogins = {
  worker_online: true,
  platforms: [
    {
      id: 'xiaohongshu',
      name: '小红书',
      url: 'https://www.xiaohongshu.com/explore',
      state: 'logged_in',
      observed_state: 'unknown',
      account_mismatch: true,
      account_id: 'me',
      checked_at: '2026-10-31T01:00:00Z',
      reason: '已确认登录，暂未获得新的明确检查结果'
    }
  ]
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  $loginWorker.set(null)
  $loginRequest.set(null)
  $loginNavigation.set(null)
})

it('exports recent login diagnostics only after the operator clicks export', async () => {
  const save = vi.fn(async () => ({ count: 2, filename: 'diagnostics.txt' }))

  vi.stubGlobal('hermesDesktop', { loginDiagnostics: { export: save } })
  render(<PlatformLoginsPanel ctx={{ rest: async () => response } as unknown as PluginContext} owner={owner} />)
  await screen.findByText('已登录')
  expect(save).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '导出登录诊断' }))
  await screen.findByText(/diagnostics\.txt/)
  expect(save).toHaveBeenCalledExactlyOnceWith('all')
})

it('opens the current account history on demand and pages through task and platform changes', async () => {
  const ownerWithAccount = { ...owner, account_id: 'slot' }
  const latest = {
    id: 40, at: '2026-12-17T09:35:46Z', platform: 'xiaohongshu', name: '小红书',
    previous: 'logged_in', state: 'logged_out', source: '任务中 · 图文发布', reason: '页面持续显示登录按钮'
  }
  const rest = vi.fn(async (path: string) => {
    if (path === '/platforms') { return response }
    if (path === '/platforms/login-history?before=40') {
      return { items: [{ ...latest, id: 39, source: '运营平台', state: 'logged_in', previous: 'unknown', reason: '' }], before: null }
    }
    return { items: [{ ...latest, id: 41, previous: 'logged_out' }, latest], before: 40 }
  })
  render(<PlatformLoginsPanel ctx={{ rest } as unknown as PluginContext} owner={ownerWithAccount} />)
  await screen.findByText('已登录')
  expect(rest).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button', { name: '查看登录日志' }))
  const panel = within(await screen.findByRole('dialog', { name: '登录日志' }))
  const table = within(await panel.findByRole('table', { name: '登录检查记录' }))
  expect(table.getAllByRole('row')).toHaveLength(3)
  const row = table.getAllByRole('row')[2]
  expect(row.textContent).toContain('任务中 · 图文发布')
  expect(row.textContent).toContain('页面持续显示登录按钮')
  expect(row.textContent).toContain('已登录 → 需要登录')
  expect(row.textContent).toContain('小红书')
  expect(row.querySelector('time')?.dateTime).toBe(latest.at)
  fireEvent.click(panel.getByRole('button', { name: '下一页' }))
  expect(await panel.findByText('运营平台')).toBeTruthy()
  expect(rest).toHaveBeenLastCalledWith('/platforms/login-history?before=40', { owner: ownerWithAccount })
  fireEvent.keyDown(panel.getByRole('table'), { key: 'Escape' })
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
})

it('keeps confirmed login visible alongside an inconclusive check and an account warning', async () => {
  $loginWorker.set({ owner, worker: 'window' })
  const rest = vi.fn(async () => response)
  render(<PlatformLoginsPanel ctx={{ rest } as unknown as PluginContext} owner={owner} />)
  expect(await screen.findByText('已登录')).toBeTruthy()
  expect(screen.getByText('最近检查结果：无法确认')).toBeTruthy()
  expect(screen.getByText('账号与运营规则不匹配')).toBeTruthy()
  expect(screen.getByText('平台登录状态 · 1 个待检查或处理')).toBeTruthy()
  expect(screen.getByText(/上次检查：/)).toBeTruthy()
  expect(rest).toHaveBeenCalledWith('/platforms?worker=window', { owner })
  fireEvent.click(screen.getByRole('button', { name: '小红书检查／登录' }))
  expect($loginRequest.get()).toMatchObject({ owner, platform: 'xiaohongshu', url: response.platforms[0].url })
})

it('does not offer another Profile login or paint a late response from that Profile', async () => {
  $loginWorker.set({ owner, worker: 'window' })
  let resolve!: (value: PlatformLogins) => void

  const rest = vi.fn(async (_path: string, options?: any) =>
    options.owner.profile === 'one'
      ? new Promise<PlatformLogins>(r => {
          resolve = r
        })
      : { worker_online: false, platforms: [] }
  )

  const ctx = { rest } as unknown as PluginContext
  const view = render(<PlatformLoginsPanel ctx={ctx} owner={owner} />)
  await waitFor(() => expect(rest).toHaveBeenCalledOnce())
  view.rerender(<PlatformLoginsPanel ctx={ctx} owner={{ connectionId: 'local', profile: 'two' }} />)
  await act(async () => resolve(response))
  expect(screen.queryByText('小红书')).toBeNull()
  expect(await screen.findByText(/当前 Profile 的桌面执行窗口未连接/)).toBeTruthy()
})
