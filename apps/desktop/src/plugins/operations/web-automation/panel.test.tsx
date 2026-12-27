import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { Api, Guest } from '../types'
import { $workspaces, ownerKey, type WorkspaceCatalog } from '../workspace-state'

import { DraftApproval, DraftLesson } from './draft-lesson'
import { WebAssistant } from './panel'

vi.mock('@hermes/plugin-sdk', async importOriginal => ({
  ...(await importOriginal<Record<string, unknown>>()),
  useValue: (await import('@nanostores/react')).useStore
}))

afterEach(() => {
  cleanup()
  $workspaces.set({})
})

it('账号核对和自动保存许可须主动勾选，取消按钮的按键不确认外部填写', () => {
  const close=vi.fn()
  const approve=vi.fn()
  const preview = {title:'茶',body:'新茶', account:'author',origin:'https://books.example',ticket:'local',option:'demo'}
  const rule = {path:'/drafts/new', title:'title', body:'plaintext', order:'title-first'} as const
  render(<DraftApproval approve={approve} close={close} pathname={rule.path} preview={preview} rule={rule}/>)
  expect(screen.getByText(/空白纯文本编辑区/)).toBeTruthy()
  const confirm=screen.getByRole('button',{name:'填写一次'})
  const cancel=screen.getByRole('button',{name:'取消'})
  expect(confirm).toHaveProperty('disabled',true)
  fireEvent.click(confirm)
  fireEvent.click(screen.getByRole('checkbox'))
  expect(confirm).toHaveProperty('disabled',false)
  fireEvent.keyDown(cancel,{key:'Enter'})
  fireEvent.keyDown(cancel,{key:' '})
  expect(approve).not.toHaveBeenCalled()
  fireEvent.click(confirm)
  expect(approve).toHaveBeenCalledOnce()
})

it.each([
  {path: '/drafts/new', body: 'semantic', intent: undefined, message: /当前后台不支持按标签识别草稿/},
  {path: '/drafts/new', body: 'plaintext', intent: undefined, message: /当前后台不支持纯文本编辑区/},
  {path: '/studio/story-pad', body: 'body', intent: 'article', message: /当前后台不支持学习新建路径/}
])('不向旧后台提交不兼容的字段示范 $path', async ({path, body, intent, message}) => {
  const guest = Object.assign(render(<div />).container, {
    getURL: () => 'https://books.example' + path,
    executeJavaScript: vi.fn(async () => ({
      shape: {documentTime: 10, title: 'title', body, intent, titleLimit: -1, bodyLimit: -1, order: 'title-first',
        ...(body === 'semantic' ? {field_digest:'a'.repeat(64)} : {})},
      account: {state: 'logged_in', account_id: 'reader'}
    }))
  }) as unknown as Guest

  const api = vi.fn(async (path:string) => path === '/policy' ? { version: 3 } : { generation: 1, draft_lesson: 1 })
  render(<DraftLesson acquire={async () => true} api={api as unknown as Api} back={vi.fn()} guest={guest}
    home="https://books.example/" release={vi.fn()} site={'manual-' + 'a'.repeat(32)} worker="desk" />)
  fireEvent.click(screen.getByText('接管并识别空白草稿页'))
  await screen.findByText(message)
  expect(api.mock.calls.map(([path]) => path)).toEqual(['/policy','/worker/web-check'])
})

it.each([
  ['学习草稿字段', '接管并识别空白草稿页', '草稿教学'],
  ['学习评论通知', '接管并识别评论列表', '评论教学']
])('只在手动平台主动选择%s时检查兼容性，旧后台不读取页面或调用模型', async (lesson, inspect, feature) => {
  const owner = { profile: 'one', connectionId: 'local', account_id: 'slot' }
  const selected = { business_id: 'biz', topic_id: 'current' }
  const catalog = { current_business_id: 'biz', businesses: [{ id: 'biz', account: 'slot' }] } as WorkspaceCatalog
  $workspaces.set({ [ownerKey(owner)]: { selected, catalog } })

  const guest = Object.assign(render(<div />).container, {
    getURL: () => 'https://books.example/drafts/new', executeJavaScript: vi.fn()
  }) as unknown as Guest

  const rest = vi.fn(async (path:string) => path.startsWith('/policy?') ? { version: 3 } : { generation: 1 })

  const props = { ctx: {rest} as unknown as PluginContext, owner, home:'https://books.example/', guest,
    acquire:vi.fn(async () => true), release:vi.fn(async () => {}), visible:true, worker:'worker' }

  const view = render(<WebAssistant {...props} site="zhihu" />)
  fireEvent.click(screen.getByText('网页助手 · 探索与学习'))
  expect(screen.queryByText(lesson)).toBeNull()
  view.rerender(<WebAssistant {...props} site={'manual-' + 'a'.repeat(32)} />)
  fireEvent.click(screen.getByText('网页助手 · 探索与学习'))
  fireEvent.click(screen.getByText(lesson))
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText(inspect))
  await screen.findByText('请使用支持' + feature + '的配套后台')
  expect(rest.mock.calls.map(([path]) => path.split('?')[0])).toEqual(['/policy','/worker/web-check'])
  expect(guest.executeJavaScript).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', {name:'结束接管'}))
  await screen.findByText(lesson)
  expect(props.release).toHaveBeenCalledOnce()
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
