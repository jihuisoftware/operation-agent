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

function setup(focus = false, response: 'ok' | 'legacy' | 'lost' | 'bad-count' = 'ok') {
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

      if (focus) {
        return { items: [comment()], total: 1, page: 1, total_pages: 1 }
      }

      return { items: [], total: 0, page: 1, total_pages: 1 }
    }

    if (focus && route.startsWith('/messages/' + comment().id)) {
      return comment()
    }

    if (route.startsWith('/policy?')) {
      return { version: 2 }
    }

    if (route.startsWith('/worker/web-check?')) {
      return { generation: 3, notification_lesson: 1, notification_sections: 1,
        notification_receipt: response === 'legacy' ? undefined : 1 }
    }

    if (route.startsWith('/worker/notification-lesson?')) {
      if (body?.action === 'receive') {
        received = true

        if (response !== 'ok') { throw Error('内部异常：想了解绿茶') }

        return { added: 1, skipped: 0 }
      }

      if (body?.action === 'receipt') {
        return { added: response === 'bad-count' ? 8 : 1, skipped: 0 }
      }

      return { issued, review: 'checked', matches: true, state: { version: 1, passes: 2, rule: body?.rule } }
    }

    return { items: [] }
  })

  const ctx = {
    rest,
    storage: { get: (_: string, fallback: unknown) => fallback, set: vi.fn() }
  } as unknown as PluginContext

  const layout = {
    channel: 'main:comments',
    actor: 'reader',
    documentTime: 10,
    basis: 'label',
    list: 'ol',
    body: 'p',
    marker: 'id',
    count: 1
  }

  const guest = Object.assign(render(<div />).container, {
    getURL: () => url + 'talk',
    executeJavaScript: vi.fn(async () => ({ layouts: [layout], rows: [['comment-4', '想了解绿茶']] }))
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

it.each(['legacy', 'lost', 'bad-count'] as const)('收件响应丢失后只核对本地计数，保留原主题查看入口 (%s)', async mode => {
  const f = setup(false, mode)
  f.desk()
  await f.open()
  fireEvent.click(await screen.findByText('接管并识别评论列表'))
  fireEvent.click(await screen.findByText('预览本页评论'))
  fireEvent.click(await screen.findByText('确认接收 1 条'))
  const show = await screen.findByText('结束接管并查看评论')

  const imports = f.rest.mock.calls.map(([, options]) => options?.body)
    .filter(body => body?.action === 'receive' || body?.action === 'receipt')

  expect(imports.map(body => body?.action)).toEqual(mode === 'legacy' ? ['receive'] : ['receive', 'receipt'])
  expect(imports[1] ?? {}).not.toHaveProperty('rows')
  expect(screen.queryByText(/想了解绿茶/)).toBeNull()
  expect(screen.queryByText('确认接收 1 条')).toBeNull()
  expect(screen.getByText(mode === 'lost' ? /新增 1 条/ : /接收结果未确认/)).toBeTruthy()
  fireEvent.click(show)
  await waitFor(() => expect(f.navigate).toHaveBeenCalledTimes(1))
  expect(f.release).toHaveBeenCalledTimes(1)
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

function comment() {
  return {
    id: '7'.repeat(64),
    state: 'manual',
    text: '哪天开放？',
    kind: 'reply',
    account: 'reader',
    platform: site,
    action_id: '',
    revision: '1:',
    site_reply: {
      state: 'reviewed',
      review: 'review-secret',
      text: '周末开放。',
      origin: { channel: 'main:comments', match: '1'.repeat(64), reviewed: true }
    }
  }
}

it('从已复核回复回到原评论，只转交定位标识，打开面板不接管也不读网页', async () => {
  const f = setup(true)
  fireEvent.click(await screen.findByText('哪天开放？'))
  fireEvent.click(await screen.findByRole('button', { name: '到网站核对原评论' }))
  const pending = $loginRequest.get()
  expect(pending?.platform).toBe(site)
  expect(JSON.stringify(pending)).not.toMatch(/哪天开放|周末开放|review-secret/)
  f.desk()
  await screen.findByRole('button', { name: '接管并标出原评论' })
  expect(f.openManual).toHaveBeenCalledWith(site, true)
  expect(f.acquire).not.toHaveBeenCalled()
  expect(f.guest.executeJavaScript).not.toHaveBeenCalled()
  expect(f.navigate).not.toHaveBeenCalled()

  fireEvent.click(screen.getByRole('button', { name: '结束接管并返回原评论' }))
  await waitFor(() =>
    expect(f.navigate).toHaveBeenCalledWith(
      '/interactions?tab=messages&platform=' +
        site +
        '&source=reply&record=' +
        comment().id +
        '&business_id=tea&topic_id=green'
    )
  )
})

it('未复核的改文不会把旧回复带回网站', async () => {
  setup(true)
  fireEvent.click(await screen.findByText('哪天开放？'))
  const input = await screen.findByDisplayValue('周末开放。')
  fireEvent.change(input, { target: { value: '需核对新的安排。' } })
  expect(screen.queryByText('到网站核对原评论')).toBeNull()
  expect(screen.queryByText('复制已复核回复')).toBeNull()
  expect($loginRequest.get()).toBeNull()
})
