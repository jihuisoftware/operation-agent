import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { $assistantRequest, $loginRequest } from './login-state'
import { MessagePage } from './message-page'
import { $showOperationsBrowser } from './state'
import type { Guest } from './types'
import { usePlatformLogin } from './use-platform-login'
import { WebAssistant } from './web-automation/panel'
import { $workspaces, ownerKey, type WorkspaceCatalog } from './workspace-state'

const site = 'manual-' + 'c'.repeat(32)
const owner = { ...host.state.requestOwner.get(), account_id: 'one' }
const url = 'https://tea.example/'
const selected = { business_id: 'tea', topic_id: 'green' }

function switchTo(epoch: number) {
  const catalog = {
    accounts: [{ id: 'one', manual_platforms: [{ id: site, name: '茶站', url }] }],
    businesses: [{ id: 'tea', account: 'one', archived: 0, paused: 0 }],
    topics: [{ id: 'green', business_id: 'tea', archived: 0 }],
    pull_platforms: [site],
    current_business_id: 'tea',
    run_epoch: epoch
  } as WorkspaceCatalog

  $workspaces.set({ [ownerKey(owner)]: { selected, catalog } })
}

function setup() {
  switchTo(10)
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  const openManual = vi.fn()
  const release = vi.fn(async () => {})
  const acquire = vi.fn(async () => true)
  const issued = Math.floor(Date.now() / 1000)
  const reads = vi.fn()
  let received = false

  const rest = vi.fn(async (route: string, options?: { body?: { action: string; rule: unknown } }) => {
    const body = options?.body

    if (route.startsWith('/platforms?')) {
      return { platforms: [], manual_platforms: [{ id: site, state: 'logged_in' }] }
    }

    if (route.startsWith('/messages?')) {
      reads()

      return { items: [], total: 0, page: 1, total_pages: 1 }
    }

    if (route.startsWith('/policy?')) {
      return { version: 2 }
    }

    if (route.startsWith('/worker/web-check?')) {
      return { generation: 3, notification_lesson: 1, notification_sections: 1 }
    }

    if (route.startsWith('/worker/notification-lesson?')) {
      if (body?.action === 'receive') {
        received = true

        return { added: 1, skipped: 0 }
      }

      return { issued, review: 'checked', matches: true, state: { version: 1, passes: 2, rule: body?.rule } }
    }

    return { items: [] }
  })

  const ctx = {
    rest,
    storage: { get: (_: string, fallback: unknown) => fallback, set: vi.fn() }
  } as unknown as PluginContext

  const layout = { channel: 'main:comments', actor: 'reader', documentTime: 10, basis: 'label', list: 'ol', body: 'p', marker: 'id', count: 1 }

  const guest = Object.assign(render(<div />).container, {
    getURL: () => url + 'talk',
    executeJavaScript: vi.fn(async () => ({ layouts:[layout], rows: [['comment-4', '想了解绿茶']] }))
  }) as unknown as Guest

  function Desk() {
    usePlatformLogin({ openManual, openPage: vi.fn(), owner, worker: 'desk', takeOver: vi.fn() })

    return (
      <WebAssistant
        acquire={acquire}
        ctx={ctx}
        guest={guest}
        home={url}
        owner={owner}
        release={release}
        site={site}
        visible
        worker="desk"
      />
    )
  }

  render(
    <MemoryRouter initialEntries={['/interactions?tab=messages&platform=' + site + '&source=reply']}>
      <MessagePage ctx={ctx} />
    </MemoryRouter>
  )

  const open = async () => {
    fireEvent.click(screen.getByLabelText('选择拉取平台'))
    fireEvent.click(await screen.findByRole('button', { name: '茶站评论教学' }))
  }

  return {
    open,
    navigate,
    reads,
    rest,
    openManual,
    release,
    acquire,
    guest,
    desk: () => render(<Desk />),
    received: () => received
  }
}

afterEach(() => {
  cleanup()
  $workspaces.set({})
  $assistantRequest.set(null)
  $loginRequest.set(null)
  $showOperationsBrowser.set(false)
  vi.restoreAllMocks()
})

it('从消息进入本站教学，确认后刷新当前列表，结束接管后按业务和主题查看评论', async () => {
  const f = setup()
  f.desk()
  await f.open()
  const inspect = await screen.findByText('接管并识别评论列表')
  expect(f.openManual).toHaveBeenCalledWith(site, true)
  expect(f.acquire).not.toHaveBeenCalled()
  expect(f.guest.executeJavaScript).not.toHaveBeenCalled()
  expect(f.rest.mock.calls.some(([route]) => /sync-notifications|pull-platforms/.test(route))).toBe(false)
  fireEvent.click(inspect)
  fireEvent.click(await screen.findByText('预览本页评论'))
  const confirm = await screen.findByText('确认接收 1 条')
  const before = f.reads.mock.calls.length
  expect(f.received()).toBe(false)
  fireEvent.click(confirm)
  const show = await screen.findByText('结束接管并查看评论')
  await waitFor(() => expect(f.reads.mock.calls.length).toBeGreaterThan(before))
  expect(f.received()).toBe(true)
  expect(f.navigate).not.toHaveBeenCalled()
  f.release.mockRejectedValueOnce(Error('offline'))
  fireEvent.click(show)
  await screen.findByText(/结束接管未确认/)
  expect(f.navigate).not.toHaveBeenCalled()
  fireEvent.click(show)
  await waitFor(() =>
    expect(f.navigate).toHaveBeenCalledWith(
      '/interactions?tab=messages&platform=' + site + '&source=reply&business_id=tea&topic_id=green'
    )
  )
})

it('切换业务再切回后丢弃旧的教学导航，不自动打开网页或接管', async () => {
  const f = setup()
  await f.open()
  expect($loginRequest.get()?.platform).toBe(site)
  act(() => switchTo(12))
  f.desk()
  await waitFor(() => expect($loginRequest.get()).toBeNull())
  expect(f.openManual).not.toHaveBeenCalled()
  expect(f.acquire).not.toHaveBeenCalled()
  expect(f.guest.executeJavaScript).not.toHaveBeenCalled()
})
