import { host, type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { $loginRequest, $loginWorkers, loginOwnerKey } from '../login-state'
import { $workspaces, ownerKey } from '../workspace-state'

import { WritingTraining } from './room'

afterEach(() => {
  cleanup()
  $workspaces.set({})
  $loginRequest.set(null)
  $loginWorkers.set({})
})
const site = 'manual-' + 'e'.repeat(32)

const website = {
  origin: 'https://tea.example', account_hint:'账号尾号 1234', purpose:'新建文章', verified:true,
  target: {topic_id:'tea',business_id:'biz',account:'slot',epoch:3},
  blocked:false, passes:2, version:3, limits:{title:4,body:6}, editor:'多行文本框'
}

function launch(target: typeof website | null, state = '') {
  const row = {id:'version', parent:'', title:'早春茶🍵', body:'正文。', kind:'AI', at:'2026-12-26T08:00:00Z'}
  const session = { id:'one', mode:'自由试写',scene:'日常记录', versions:[row], seed:'茶叶',links:{},updated:1}

  const base = { active:true, topic:'茶', platforms:{[site]:'演示站', xiaohongshu:'小红书'}, scope:'current',
    stamp:'initial',sessions:[session],scenes:['自动判断'],tags:[],dimensions:[],rules:[],stats:{count:0,
      first_count:0,problems:[]},sources:[{id:'old',title:'开门时间',signature:'edition'}],images:[],topics:[],works:[] }

  const rest = vi.fn(async (path: string, options?: {body?: Record<string,unknown>}) => {
    const platform = options?.body?.platform ?? new URL(path, 'https://desk.example').searchParams.get('platform')

    if (platform === site && !target) {throw new Error('{"detail":"请重新检查登录"}')}

    if (options?.body?.action === 'prepare_web') {state = 'ready'}

    if (options?.body?.action === 'withdraw_web') {state = ''}
    const picks = state ? {version:{state,at:row.at}} : {}

    return platform === site ? {...base,platform,selected:row.id,website:{...target,can_prepare:target?.verified,picks}} :
      {...base,platform,sessions:[]}
  })

  const ctx = {rest,storage:{get:(key:string,d:unknown)=>key.endsWith(':selected') ? row.id : d, set:vi.fn()}} as unknown as PluginContext
  render(<WritingTraining ctx={ctx} initialArticle="" initialPlatform={site}/>)

  return rest
}

it('displays only advisory counts from the verified editor and never submits to the standard channel', async () => {
  const rest = launch(website)
  const panel = within(await screen.findByRole('region',{name:'网站试写目标'}))
  expect(panel.getByText(/tea.example/)).toBeTruthy()
  expect(panel.getByText(/账号尾号 1234/)).toBeTruthy()
  expect(panel.getByText(/新建文章/)).toBeTruthy()
  expect(panel.getByText(/标题 5\/4.*超出 1/)).toBeTruthy()
  expect(panel.getByText(/正文 3\/6/)).toBeTruthy()
  expect(screen.queryByRole('button',{name:'送去审核'})).toBeNull()
  fireEvent.change(screen.getByLabelText('训练平台'), { target: {value:'xiaohongshu'} })
  await screen.findByLabelText('试写要求')
  expect(screen.queryByRole('region',{name:'网站试写目标'})).toBeNull()
  expect(rest).toHaveBeenCalledTimes(2)
})

it('a frozen rule is not presented as a valid length contract', async () => {
  launch({...website,verified:false,blocked:true})
  const panel = within(await screen.findByRole('region',{name:'网站试写目标'}))
  expect(panel.getByText(/已冻结/)).toBeTruthy()
  expect(panel.queryByText(/标题 5\/4/)).toBeNull()
})

it.each([true,false])('reveals only the bound website assistant without a manuscript or fill permission, active %s', async active => {
  const owner = host.state.requestOwner.get()
  const binding = {...owner,account_id:'slot'}
  $workspaces.set({[ownerKey(owner)]:{
    selected:{business_id:'biz',topic_id:'tea'},catalog:{
      run_epoch:active?3:4,current_business_id:'biz',
      businesses:[{id:'biz',name:'茶',account:'slot',archived:0,paused:0,category:''}],
      topics:[{id:'tea',business_id:'biz',name:'试写',archived:0}],
      accounts:[{id:'slot',identity:'',conflict:'',held:0,manual_platforms:[{id:site,name:'书库',url:'https://tea.example/home'}]}]
    }
  }})
  $loginWorkers.set({[loginOwnerKey(binding)]:'desk'})
  const rest = launch(website)
  await screen.findByRole('region',{name:'网站试写目标'})
  expect($loginRequest.get()).toBeNull()
  const open = screen.getByRole('button',{name:'打开本站网页助手'})
  fireEvent.click(open)
  expect(rest).toHaveBeenCalledTimes(1)

  if (!active) {
    expect(open).toHaveProperty('disabled',true)
    expect($loginRequest.get()).toBeNull()

    return
  }

  expect($loginRequest.get()).toEqual({
    owner:binding,id:expect.any(String),platform:site,url:'https://tea.example/home',openOnly:true,showAssistant:true
  })
})

it('manual site access loss leaves an explicit way back to a different workbook', async () => {
  const rest = launch(null)
  await screen.findByText(/请重新检查登录/)
  expect(rest).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button',{name:'返回小红书训练室'}))
  await screen.findByLabelText('试写要求')
  expect(rest).toHaveBeenCalledTimes(2)
})

it('requires a deliberate source choice and separate confirmation, then allows withdrawal before transfer', async () => {
  const rest = launch(website)
  fireEvent.click(await screen.findByRole('button',{name:'选作网页草稿'}))
  const confirm = screen.getByRole('button',{name:'仅列为本站候选'})
  expect(confirm).toHaveProperty('disabled',true)
  fireEvent.click(screen.getByLabelText(/我已核对本版文字和公开依据/))
  expect(confirm).toHaveProperty('disabled',true)
  fireEvent.change(screen.getByLabelText('网页候选的公开依据'),{target:{value:'old'}})
  expect(confirm).toHaveProperty('disabled',true)
  fireEvent.click(screen.getByLabelText(/我已核对本版文字和公开依据/))
  fireEvent.click(confirm)
  const cancel = await screen.findByRole('button',{name:'撤回网页候选'})
  expect(rest.mock.calls[1][1]?.body).toMatchObject({
    platform:site,action:'prepare_web',confirmed:true,version_id:'version',source:'old',source_signature:'edition'
  })
  expect(rest.mock.calls[1][1]?.body).not.toHaveProperty('body')
  fireEvent.click(cancel)
  await screen.findByRole('button',{name:'选作网页草稿'})
  expect(rest.mock.calls[2][1]?.body).toMatchObject({action:'withdraw_web',version_id:'version'})
  expect(rest.mock.calls.some(([path]) => path.includes('/worker'))).toBe(false)
})

it.each(['filled','uncertain'])('cannot withdraw or repeat a prior website transfer in state %s', async state => {
  launch(website,state)
  await screen.findByText(/请到原网站核对/)
  expect(screen.queryByRole('button', {name:'撤回网页候选'})).toBeNull()
  expect(screen.queryByRole('button', {name:'选作网页草稿'})).toBeNull()
})

it('an outdated candidate is withdrawable but cannot be refreshed into consent', async () => {
  const rest = launch(website,'stale')
  await screen.findByRole('button',{name:'撤回网页候选'})
  expect(screen.getByText(/原候选已失效/)).toBeTruthy()
  expect(screen.queryByRole('button', {name:'选作网页草稿'})).toBeNull()
  expect(rest).toHaveBeenCalledTimes(1)
})
