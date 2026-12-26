import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { WritingTraining } from './room'

afterEach(cleanup)
const site = 'manual-' + 'e'.repeat(32)

const website = {
  origin: 'https://tea.example', account_hint:'账号尾号 1234', purpose:'新建文章', verified:true,
  blocked:false, passes:2, version:3, limits:{title:4,body:6}, editor:'多行文本框'
}

function launch(target: typeof website | null) {
  const row = {id:'version', parent:'', title:'早春茶🍵', body:'正文。', kind:'AI', at:'2026-12-26T08:00:00Z'}
  const session = { id:'one', mode:'自由试写',scene:'日常记录', versions:[row], seed:'茶叶',links:{},updated:1}

  const base = { active:true, topic:'茶', platforms:{[site]:'演示站', xiaohongshu:'小红书'}, scope:'current',
    stamp:'initial',sessions:[session],scenes:['自动判断'],tags:[],dimensions:[],rules:[],stats:{count:0,
      first_count:0,problems:[]},sources:[],images:[],topics:[],works:[] }

  const rest = vi.fn(async (path: string) => {
    const platform = new URL(path, 'https://desk.example').searchParams.get('platform')

    if (platform === site && !target) {throw new Error('{"detail":"请重新检查登录"}')}

    return platform === site ? {...base,platform,website:target} : {...base,platform,sessions:[]}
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

it('manual site access loss leaves an explicit way back to a different workbook', async () => {
  const rest = launch(null)
  await screen.findByText(/请重新检查登录/)
  expect(rest).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button',{name:'返回小红书训练室'}))
  await screen.findByLabelText('试写要求')
  expect(rest).toHaveBeenCalledTimes(2)
})
