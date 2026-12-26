import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { Api, Guest } from '../types'

import { DraftLesson } from './draft-lesson'
import { digest } from './surface'

const home = 'https://studio.example/'
const site = 'manual-' + 'd'.repeat(32)
const link = '<a href="https://studio.example/studio/ink-pad">写文章</a>'
const start = () => fireEvent.click(screen.getByRole('button', { name: '接管并查找新建入口' }))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  window.document.body.replaceChildren()
})

function setup(html = link, supported = true) {
  vi.stubGlobal('location', new URL(home))
  window.document.body.innerHTML = '<nav><a href="' + home + 'profile/demo">我的主页</a>' + html + '</nav>'
  const nav = window.document.querySelector('nav')!
  const click = vi.fn()
  nav.addEventListener('click', click)
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{width:120,height:30}] as unknown as DOMRectList)

  const execute = vi.fn(async (code: string) => (0, eval)(code))
  const guest = Object.assign(nav, {getURL: () => home, executeJavaScript: execute}) as unknown as Guest

  const api = vi.fn(async (path: string, body: unknown) => {
    if (path === '/policy') { return { version: 4 } }

    if (path === '/worker/web-check') { return { generation: 8, draft_lesson: 1, draft_entries: supported ? 1 : undefined } }

    expect(path).toBe('/worker/draft-lesson')
    expect(body).toMatchObject({action:'entries',principal:await digest('demo'), generation:8, worker:'desk',site})
    expect(JSON.stringify(body)).not.toMatch(/ink-pad|写文章|demo|https:|入口|private-text/)

    return {state:{route:{path:'learned',intent:'article',path_digest:await digest([site, '/studio/ink-pad'])},
      passes:2, version:7, blocked:false}}
  })

  render(<DraftLesson acquire={async () => true} api={api as unknown as Api} back={vi.fn()} guest={guest}
    home={home} release={vi.fn()} site={site} worker="desk" />)

  return { nav, api, click, execute }
}

it('lists only visible same-site creation links and matches the saved route without starting a lesson', async () => {
  const { api, click, nav } = setup(link + '<a href="' + home + 'posts/new">发帖</a>' +
    '<a href="https://other.example/write">写文章</a><a href="' + home + 'inbox">写文章</a>' +
    '<a href="' + home + 'studio/new?private-text">写文章</a><a href="' + home + 'pay" hidden>新建草稿</a>')

  expect(api).not.toHaveBeenCalled()
  start()
  const region = within(await screen.findByRole('region', {name: '候选新建入口'}))
  expect(region.getByText(/路径已验证/)).toBeTruthy()
  expect(region.getByText('/studio/ink-pad')).toBeTruthy()
  expect(region.getByText('/posts/new')).toBeTruthy()
  expect(region.getAllByRole('button')).toHaveLength(2)
  expect(click).not.toHaveBeenCalled()
  fireEvent(nav, new Event('did-navigate-in-page'))
  expect(screen.queryByRole('region', {name: '候选新建入口'})).toBeNull()
})

it.each(['link', 'account'])('discards the offer when the %s changes before highlighting', async drift => {
  const { nav, click } = setup()
  start()
  const region = within(await screen.findByRole('region', {name: '候选新建入口'}))
  const anchor = nav.querySelectorAll('a')[drift === 'link' ? 1 : 0]
  anchor.href = home + (drift === 'link' ? 'studio/another' : 'profile/another')
  fireEvent.click(region.getByRole('button'))
  await screen.findByRole('alert')
  expect(screen.queryByRole('region', {name:'候选新建入口'})).toBeNull()
  expect(click).not.toHaveBeenCalled()
})

it.each([
  link + link,
  link + '<input type="password">',
  link + '<section data-private></section>',
  link + '<iframe></iframe>',
  link + '<div role="dialog">请先验证</div>',
  link.replace('href=', 'download href='),
  link.replace('href=', 'onclick="send()" href='),
  link.replace('写文章', '立即发布')
])('declines private pages and ambiguous or unsafe entry points %#', async html => {
  const { api, click } = setup(html)
  start()
  await screen.findByRole('alert')
  expect(api.mock.calls.some(([route]) => route === '/worker/draft-lesson')).toBe(false)
  expect(click).not.toHaveBeenCalled()
})

it.each(['invalid', 'rejected'])('does not expose unexpected guest data on %s responses', async mode => {
  const {api, execute} = setup()

  if (mode === 'rejected') {
    execute.mockRejectedValueOnce(new Error('private-text'))
  } else {
    execute.mockResolvedValueOnce({account:'demo', documentTime:10,
      entries:[{intent:'article', path:'https://other.example/?private-text'}]})
  }

  start()
  const warning = await screen.findByRole('alert')
  expect(warning.textContent).not.toContain('private-text')
  expect(screen.queryByRole('region', { name: '候选新建入口' })).toBeNull()
  expect(api.mock.calls.some(([route]) => route === '/worker/draft-lesson')).toBe(false)
})

it('requires explicit support from the paired backend before observing navigation', async () => {
  const { execute } = setup(link, false)
  start()
  await screen.findByRole('alert')
  expect(execute).not.toHaveBeenCalled()
})
