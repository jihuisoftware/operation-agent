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

it('助手按当前主题规划，接管代次改变时重新预览，确认后才记录经验', async () => {
  const owner = { profile: 'one', connectionId: 'local', account_id: 'slot' }
  const selected = { business_id: 'biz', topic_id: 'current' }
  const catalog = { current_business_id: 'biz', businesses: [{ id: 'biz', account: 'slot' }] } as WorkspaceCatalog
  $workspaces.set({ [ownerKey(owner)]: { selected, catalog } })
  const home = 'https://platform.invalid/'

  const guest = Object.assign(render(<div />).container, {
    getURL: () => home,
    executeJavaScript: vi.fn(async () => ({
      privatePage: false,
      identity: '',
      login: 'logged_out',
      controls: [],
      counts: { search: 0 }
    }))
  }) as unknown as Guest

  let generation = 1
  const requests: string[] = []

  const rest = async (path: string) => {
    const [command, query] = path.split('?')
    expect(new URLSearchParams(query).get('topic_id')).toBe('current')
    requests.push(command)

    if (command === '/policy') {
      return { version: 1, policy: { publish_method: 'hybrid' } }
    }

    if (command === '/worker/web-check') {
      return { generation }
    }

    if (command === '/worker/web-plan') {
      return { steps: ['检查登录'], source: generation === 1 ? 'model' : 'memory' }
    }

    if (command === '/worker/web-plan-result') {
      return { saved: true }
    }

    throw Error(command)
  }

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
      worker="worker"
    />
  )
  fireEvent.click(screen.getByText('网页助手 · 探索与学习'))
  fireEvent.change(screen.getByLabelText('网页操作目标'), { target: { value: '现在是什么登录状态呀' } })
  fireEvent.click(screen.getByText('接管并执行'))
  await screen.findByText(/模型建议/)
  generation++
  fireEvent.click(screen.getByText('确认执行'))
  await screen.findByText(/复用计划/)
  expect(requests).not.toContain('/worker/web-plan-result')
  fireEvent.click(screen.getByText('确认执行'))
  await screen.findByText(/已记住核验通过/)
  expect(screen.getByText(/未登录/)).toBeTruthy()
  expect(requests.filter(x => x === '/worker/web-plan-result')).toHaveLength(1)
})
