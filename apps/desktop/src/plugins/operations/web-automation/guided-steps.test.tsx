import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { Guest } from '../types'
import { $workspaces, ownerKey, type WorkspaceCatalog } from '../workspace-state'

import { WebAssistant } from './panel'

vi.mock('@hermes/plugin-sdk', async importOriginal => ({
  ...(await importOriginal<Record<string, unknown>>()),
  useValue: (await import('@nanostores/react')).useStore
}))

afterEach(() => {
  cleanup()
  $workspaces.set({})
})

function setup() {
  const owner = { profile: 'one', connectionId: 'local', account_id: 'slot' }
  const selected = { business_id: 'biz', topic_id: 'current' }
  const catalog = { current_business_id: 'biz', businesses: [{ id: 'biz', account: 'slot' }] } as WorkspaceCatalog
  $workspaces.set({ [ownerKey(owner)]: { selected, catalog } })
  const home = 'https://community.example/'

  const page = {
    url: home,
    documentTime: 20,
    identity: 'reader',
    generation: 8,
    lists: 0,
    version: 3,
    privatePage: false
  }

  const guest = Object.assign(render(<div />).container, {
    getURL: () => page.url,
    executeJavaScript: async () => ({
      privatePage: page.privatePage,
      login: 'logged_in',
      identity: page.identity,
      documentTime: page.documentTime,
      controls: [],
      counts: { search: 0, fields: 2, lists: page.lists }
    })
  }) as unknown as Guest

  const rest = vi.fn(async (path: string) =>
    path.startsWith('/policy?')
      ? { version: page.version, policy: { publish_method: 'normal' } }
      : { generation: page.generation }
  )

  render(
    <WebAssistant
      acquire={async () => true}
      ctx={{ rest } as unknown as PluginContext}
      guest={guest}
      home={home}
      owner={owner}
      release={async () => {}}
      site="manual-demo"
      visible
      worker="desk"
    />
  )
  fireEvent.click(screen.getByText('网页助手 · 探索与学习'))
  fireEvent.change(screen.getByLabelText('网页操作目标'), { target: { value: '检查登录，读取列表，查看表单' } })
  fireEvent.click(screen.getByText('接管并执行'))

  return page
}

it('只读列表未核实就暂停，继续时不重做已核实的步骤', async () => {
  const page = setup()
  const next = await screen.findByRole('button', { name: '从第 2 步继续' })
  expect(screen.queryByText(/可见表单控件/)).toBeNull()
  page.lists = 3
  fireEvent.click(next)
  await screen.findByText(/3 · 查看表单/)
  expect(screen.getByText(/2 · 读取列表/).textContent).toContain('3 条')
  expect(screen.queryByText(/1 · 检查登录/)).toBeNull()
})

it.each([
  { generation: 9 },
  { version: 4 },
  { identity: 'other' },
  { url: 'https://community.example/list' },
  { documentTime: 21 },
  { privatePage: true }
])('继续前拒绝已失效的页面或授权 %o', async drift => {
  const page = setup()
  const next = await screen.findByRole('button', { name: '从第 2 步继续' })
  Object.assign(page, drift, { lists: 2 })
  fireEvent.click(next)
  await screen.findByText(/原步骤已失效/)
  expect(screen.queryByText(/可见表单控件/)).toBeNull()
  expect(screen.getByText('接管并执行')).toBeTruthy()
})
