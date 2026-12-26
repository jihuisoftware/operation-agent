import { host, type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'

import { SectionPage } from '../section-page'
import { SourceLibrary } from '../source-library'
import { $workspaces, ownerKey } from '../workspace-state'

vi.mock('@hermes/plugin-sdk', async original => {
  const sdk = await original<{host: typeof host}>()
  const { atom } = await import('nanostores')

  return { ...sdk, host: { ...sdk.host, navigate: vi.fn(), state: { ...sdk.host.state,
    requestOwner: atom({ connectionId:'local', profile:'writer' }) } } }
})

const one = { business_id:'shop', topic_id:'walk' }
const key = () => ownerKey(host.state.requestOwner.get())
afterEach(() => {
  cleanup()
  $workspaces.set({})
  vi.clearAllMocks()
})

function setup() {
  $workspaces.set({[key()]: {selected:one}})

  const a = { id:'old-source', title:'老街开放日', day:'2026-02-01', url:'https://example.org/1', state:'read',
    excerpt:'春日开放', signature:'first', shortened:true }

  const b = {...a, id:'new-source', title:'周末安排', excerpt:'周六须预约', signature:'second', shortened:false}

  const base = { active:true, topic:'散步', platform:'xiaohongshu', platforms:{xiaohongshu:'小红书', zhihu:'知乎'},
    scope:'current', stamp:'fresh', sessions:[], scenes:['自动判断'], tags:[], dimensions:['标题'],
    rules:[], stats:{count:0,first_count:0,problems:[]}, sources:[a,b], images:[], topics:[], works:[] }

  const commands: Record<string,unknown>[] = []
  const previews: Record<string,unknown>[] = []

  const rest = vi.fn(async (path: string, request?: {body?: Record<string,unknown>}) => {
    const url = new URL(path, 'https://desk.invalid')

    if (url.pathname === '/sources') {
      const item = url.searchParams.get('page') === '2' ? b : a
      const training = url.searchParams.has('training') ? { ...one,context:'scope',tickets:{[item.id]:'check-'+item.id} } : undefined

      return { items:[item], topic:'散步', page:item===b?2:1,total_pages:2,version:4,selected_count:0,total:2,training }
    }

    const body = request?.body

    if (url.pathname === '/writing-training/selection' && body) {
      previews.push(body)

      return {...base,platform:body.platform,selection:[a,b]}
    }

    if (url.pathname === '/writing-training' && body) {
      commands.push(body)

      const version = {id:'trial',parent:'',kind:'AI',title:'新的出行建议',body:'周六须提前预约。',at:'2026-12-20T10:00:00Z'}

      const session = {id:'activity', mode:'自由试写',scene:'日常记录',seed:body.seed,links:body.source_editions,
        versions:[version],updated:1000}

      return {...base, platform:body.platform, sources:[], stamp:'saved',selected:version.id,sessions:[session], notice:'已保存'}
    }

    if (url.pathname === '/writing-training/evidence' && body) {
      expect(body).toEqual({platform:'zhihu',version_id:'trial',scope:'current',stamp:'saved'})

      return { items:[{...b,site:'library.example'}] }
    }

    throw Error('unexpected '+path)
  })

  const storage = { get:(key:string, fallback:unknown) => key.endsWith(':mode') ? '粘贴文章' :
    key.includes(':seed:') ? '以前未发出的要求' : fallback, set:vi.fn(), remove:vi.fn() }

  const ctx = {rest,storage} as unknown as PluginContext

  return {ctx, commands, previews, storage}
}

async function choose(ctx: PluginContext) {
  const view = render(<SourceLibrary ctx={ctx}/>)
  fireEvent.click(await screen.findByRole('button', {name:'选择试写资料'}))
  fireEvent.click(await screen.findByRole('checkbox', {name:'试写选材 老街开放日'}))
  fireEvent.click(screen.getByRole('button', {name:'下一页'}))
  fireEvent.click(await screen.findByRole('checkbox', {name:'试写选材 周末安排'}))
  const picked = within(screen.getByRole('region', {name:'本次试写选材'}))
  expect(picked.getByText(/老街开放日/)).toBeTruthy()
  fireEvent.click(picked.getByRole('button', {name:'带入训练室'}))
  const path = vi.mocked(host.navigate).mock.calls.at(-1)![0]
  expect(path).toContain('tab=training')
  expect(path).toContain('topic_id=walk')
  expect(path).not.toMatch(/source|开放日|check-|春日/)
  view.unmount()

  return path
}

it('carries exactly the selected editions from two pages and never generates on navigation', async () => {
  const {ctx,commands,previews,storage} = setup()
  const path = await choose(ctx)
  render(<MemoryRouter initialEntries={[path]}><SectionPage ctx={ctx} section="content" /></MemoryRouter>)
  const card = within(await screen.findByRole('region', {name:'从素材库带入的资料'}))
  expect(card.getByText('春日开放')).toBeTruthy()
  expect(card.getByText('周六须预约')).toBeTruthy()
  expect(previews).toEqual([{platform:'xiaohongshu',selection:[
    {id:'old-source',ticket:'check-old-source'}, {id:'new-source',ticket:'check-new-source'}]}])
  expect(screen.getByLabelText('试写要求')).toHaveProperty('value','')
  expect(commands).toEqual([])
  expect(storage.remove).not.toHaveBeenCalled()
  fireEvent.change(screen.getByLabelText('试写要求'),{target:{value:'给散步的人写一篇短笔记'}})
  fireEvent.click(screen.getByRole('button',{name:'移除试写资料 周末安排'}))
  fireEvent.change(screen.getByLabelText('训练平台'), {target:{value:'zhihu'}})
  await waitFor(() => expect(previews[1]?.platform).toBe('zhihu'))
  expect(await screen.findByLabelText('试写要求')).toHaveProperty('value','')
  fireEvent.change(screen.getByLabelText('训练平台'), {target:{value:'xiaohongshu'}})
  expect(await screen.findByLabelText('试写要求')).toHaveProperty('value','给散步的人写一篇短笔记')
  expect(screen.queryByRole('button',{name:'移除试写资料 周末安排'})).toBeNull()
  fireEvent.change(screen.getByLabelText('训练平台'), {target:{value:'zhihu'}})
  expect(commands).toEqual([])
  fireEvent.click(await screen.findByRole('button',{name:'移除试写资料 老街开放日'}))
  fireEvent.change(screen.getByLabelText('试写要求'),{target:{value:'给出行建议'}})
  fireEvent.click(screen.getByRole('button',{name:'开始试写'}))
  await waitFor(() => expect(commands).toHaveLength(1))
  expect(commands[0]).toMatchObject({platform:'zhihu',action:'generate',seed:'给出行建议',
    sources:['new-source'],source_editions:{'new-source':'second'}})
  expect(JSON.stringify(commands)).not.toMatch(/春日开放|check-|以前未发出的要求/)
  fireEvent.click(await screen.findByRole('button',{name:/核对本版资料/}))
  const sources = within(await screen.findByRole('region',{name:'本版资料依据'}))
  expect(sources.getByText(/library.example/)).toBeTruthy()
  expect(sources.getByText('周六须预约')).toBeTruthy()
  expect(sources.queryByText('春日开放')).toBeNull()
  expect(commands).toHaveLength(1)
})

it('never hydrates selected article text in another workspace', async () => {
  const {ctx,commands,previews} = setup()
  const path = await choose(ctx)
  $workspaces.set({[key()]: {selected:{...one,topic_id:'other'}}})
  render(<MemoryRouter initialEntries={[path]}><SectionPage ctx={ctx} section="content" /></MemoryRouter>)
  await screen.findByText(/选材已失效/)
  expect(commands).toEqual([])
  expect(previews).toEqual([])
  expect(screen.queryByText('春日开放')).toBeNull()
})
