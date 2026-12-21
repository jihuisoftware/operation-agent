import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { AndroidTrial } from './android-trial'
import { TrialRecord } from './trial-record'
import { ReportedTrials } from './trial-report'

afterEach(cleanup)

const draft = { id: 'trial:one', day: '2026-12-19', topic_id: 'book', title: '读书日', platform: 'book.example',
  trial_started: '2026-12-18T10:00:00Z', account: '人工发布', body: '阅读课', revision: 0,
  handoff: { version: 'check1', today: '2026-12-21' } }

const account = 'bookshop'
const url = 'https://book.example/post/coffee'

it.each(['same', 'different'] as const)('shows dated %s evidence without inferring identity or asking to repost', state => {
  const web_check = {state, observed_at: '2026-12-21T04:00:00Z'}

  const row = { ...draft, handoff: null, revision: 2, after_handoff: true, publication_day: draft.day,
    publication_url: url, publication_account: account, web_check }

  const {container} = render(<>
    <TrialRecord change={vi.fn()} row={row} />
    <ReportedTrials items={[{id:row.id, title:row.title, platform:row.platform, published_day:row.day, url, account, web_check}]} />
  </>)

  fireEvent.click(screen.getByText(/交接后已人工登记/, {selector:'summary'}))
  expect(screen.getAllByText(state === 'same' ? /网页标题和正文与样稿一致/ : /有差异，请核对原文/)).toHaveLength(2)
  expect(screen.getAllByText(/未核验账号和发布日期/)).toHaveLength(2)
  expect(container.querySelectorAll('time[datetime="' + web_check.observed_at + '"]')).toHaveLength(2)
  expect(screen.queryByRole('button', {name:'登记已人工发布'})).toBeNull()
})

it('shows independent author and publication day checks without presenting either as account ownership', () => {
  const web_check = {state:'same' as const, observed_at:'2026-12-21T04:00:00Z',
    byline:{author:'different' as const, day:'unknown' as const}}

  render(<ReportedTrials items={[{id:draft.id, title:draft.title, platform:draft.platform, published_day:draft.day, url, account, web_check}]} />)
  expect(screen.getByText(/公开署名标识有差异，发布日期无法核对/).textContent).toContain('不能证明账号归属')
})

it('keeps the unresolved fields visible after a later text-only match and does not ask for another post', () => {
  const web_check = {state:'same' as const, observed_at:'2026-12-21T04:00:00Z',
    disputes:['author' as const, 'day' as const]}

  render(<ReportedTrials items={[{id:draft.id,title:draft.title,platform:draft.platform,
    published_day:draft.day,url,account,web_check}]} />)
  expect(screen.getByText(/署名、发布日期仍有差异/).textContent).toContain('暂停用于经营分析')
  expect(screen.getByText(/同时核对公开署名和日期/)).toBeTruthy()
  expect(screen.queryByText('登记已人工发布')).toBeNull()
})

it('keeps restored trial evidence readable without offering a new submission or metric form', () => {
  const web_check = {state:'different' as const, observed_at:'2026-12-21T04:00:00Z', disputes:['text' as const]}
  render(<TrialRecord change={vi.fn()} row={{...draft, handoff:null, restored_trial:true,
    publication_url:url, publication_account:account, web_check}} />)
  fireEvent.click(screen.getByText(/读书日/))
  expect(screen.getByText(/迁移的试运营记录/)).toBeTruthy()
  expect(screen.getByText(/暂停用于经营分析/)).toBeTruthy()
  expect(screen.queryByRole('button',{name:'登记指标'})).toBeNull()
  expect(screen.queryByRole('button',{name:'登记已人工发布'})).toBeNull()
})

function fill() {
  const date = screen.getByLabelText('实际发布日期') as HTMLInputElement
  expect(date.min).toBe(draft.day)
  expect(date.max).toBe(draft.handoff.today)
  fireEvent.change(date, {target:{value:'2026-12-20'}})
  fireEvent.change(screen.getByLabelText('发布账号标识'), {target:{value:account}})
  fireEvent.change(screen.getByLabelText('公开作品链接'), {target:{value:url}})
}

it('warns about a phone handoff on the plan and clears acknowledgement on a newer handoff', () => {
  const change = vi.fn()
  const view = render(<TrialRecord change={change} row={draft} />)
  expect(screen.getByText(/读书日/).textContent).toContain('手机交接待核对')
  fireEvent.click(screen.getByText(/读书日/))
  expect(screen.queryByText(/请人工核实稿件并在平台发布/)).toBeNull()
  fill()
  const button = () => screen.getByRole('button', {name:'登记已人工发布'}) as HTMLButtonElement
  expect(button().disabled).toBe(true)
  fireEvent.click(screen.getByLabelText('已在平台核对账号、日期和作品'))
  expect(button().disabled).toBe(false)
  view.rerender(<TrialRecord change={change} row={{...draft, handoff:{...draft.handoff,version:'check2'}}} />)
  expect(button().disabled).toBe(true)
  fill()
  fireEvent.click(screen.getByLabelText('已在平台核对账号、日期和作品'))
  fireEvent.click(button())
  expect(change).toHaveBeenCalledExactlyOnceWith('release', {
    account_id:account,url,published_day:'2026-12-20',handoff_version:'check2'
  })
})

it('recovers the receipt from the phone panel after a lost response without another report or transfer', async () => {
  const send = vi.fn()
  const writes: unknown[] = []

  const rest = vi.fn(async (path:string, options:{body:Record<string, unknown>}) => {
    if (path === '/operator/trials/trial:one') {
      writes.push(options.body)
      throw new Error('response lost')
    }

    return writes.length ? {items:[],reported:[{ title:draft.title,platform:draft.platform,id:draft.id,
      account,url,published_day:'2026-12-20'}]} : {items:[{...draft, revision:'f'.repeat(64), held:true, can_clear:false}]}
  })

  render(<AndroidTrial account="slot" busy={false} ctx={{rest} as unknown as PluginContext} epoch={17} send={send} topic="book"/>)
  fireEvent.click(screen.getByText('交接试运营样稿'))
  fireEvent.click(await screen.findByText('登记已发布作品'))
  fill()
  fireEvent.click(screen.getByLabelText('已在平台核对账号、日期和作品'))
  fireEvent.click(screen.getByRole('button', { name: '登记已人工发布' }))
  expect((await screen.findByRole('alert')).textContent).toContain('刷新')
  fireEvent.click(screen.getByText('刷新试运营样稿'))
  await screen.findByText(url)
  expect(screen.getByText(/2026-12-20/).textContent).toContain(account)
  expect(screen.queryByText('登记已发布作品')).toBeNull()
  expect(writes).toEqual([{ action:'release',epoch:17,revision:0,target_topic:'book',account_id:account,
    url, published_day:'2026-12-20', handoff_version:'check1' }])
  expect(send).not.toHaveBeenCalled()
})
