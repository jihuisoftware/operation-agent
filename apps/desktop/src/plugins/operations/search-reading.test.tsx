import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { ArticleResponse } from './article-reader'
import { ReadingList, useReadingList } from './search-reading'
import type { Guest } from './types'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

const origin = 'https://book.example'
const results = origin + '/find?q=tea'
const path = '/post/earlier/'
const rule = { path:'/find', parameter:'q', layout:'article' as const }

function current(): ArticleResponse {
  const day = '2026-12-22'

  return { session:'one',revision:4,article:{
    version:1, protocol:1, passes:2, supports_open:true, rule:{route:'post',layout:'main'}
  }, timing:{
    day, slots:[],zone:'UTC',start:'08:00',end:'22:00',review:'scope',
    booking:{id:'last',day,at:'09:30',due:42,state:'success',list_group:'batch',list_expires:Date.now()/1000+60,
      completed:[{at:'09:00',count:1},{at:'09:30',count:1}]}
  } }
}

function remembered() {
  const lesson = current()
  const hook = renderHook((response: ArticleResponse) => useReadingList(response), {initialProps:lesson})

  act(() => hook.result.current.remember(lesson, {
    revision:4,session:'one',snapshot:{url:results,rule,links:['slash']},
    items:[{index:0,path,listedAt:'09:00'}]
  }, ['post_earlier']))

  return {hook,lesson}
}

it('drops a literal path when the same result becomes ineligible, even with no current choices', () => {
  const {hook,lesson} = remembered()

  expect(hook.result.current.entries).toHaveLength(1)
  act(() => hook.result.current.remember(lesson, undefined, ['post_earlier']))
  expect(hook.result.current.entries).toEqual([])
})

it('switching back cannot restore a list from an earlier window', () => {
  const {hook, lesson} = remembered()

  hook.rerender({...lesson,session:'other'})
  expect(hook.result.current.entries).toEqual([])
  hook.rerender(lesson)
  expect(hook.result.current.entries).toEqual([])
})

it('clears the list at the end of the topic day', async () => {
  vi.useFakeTimers()
  const {hook} = remembered()

  expect(hook.result.current.entries).toHaveLength(1)
  await act(() => vi.advanceTimersByTimeAsync(61000))
  expect(hook.result.current.entries).toEqual([])
})

it.each(['correct','redirect','unsafe'])('requires renewed confirmation and exact arrival for %s', async condition => {
  const {hook,lesson} = remembered()
  const update = vi.fn()
  const fail = vi.fn()
  let address = results
  const loadURL = vi.fn(async (url: string) => { address = condition === 'redirect' ? origin + '/post/other' : url })
  const inspect = vi.fn(async () => condition === 'unsafe' ? null : {safe:true})
  const guest = Object.assign(new EventTarget(), {getURL:()=>address, loadURL, executeJavaScript:inspect}) as unknown as Guest

  const api = vi.fn(async (action:string, _body:Record<string, unknown>): Promise<ArticleResponse> => ({
    ...lesson, attempt:'link-test',expires:Date.now()/1000+4,
    opening:action === 'article_list_open' ? 'check_link' : action === 'article_list_go' ? 'open_link' : 'landed',
    reading:'picked-' + 'f'.repeat(32),listed_at:'09:00'
  }))

  render(<ReadingList api={api} busy={false} current={lesson} guest={guest} list={hook.result.current}
    origin={origin} rule={rule} task={job => void job({origin,guest,site:'demo',assertCurrent:vi.fn()}).catch(fail)}
    update={update} />)
  fireEvent.click(screen.getByText('核对待读网址'))
  expect(screen.getByRole('dialog').textContent).toContain(origin + path)
  expect(api).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('确认只打开这篇'))

  if (condition === 'correct') {
    await waitFor(() => expect(update).toHaveBeenCalledWith({exactPath:path,ids:['post_earlier'],search:'picked-'+'f'.repeat(32)}))
    expect(api.mock.calls.map(([name])=>name)).toEqual(['article_list_open','article_list_go','article_list_landed'])
    expect(inspect).toHaveBeenCalledTimes(2)
  } else {
    await waitFor(() => expect(fail).toHaveBeenCalledTimes(1))
    expect(update).not.toHaveBeenCalled()
  }

  expect(loadURL).toHaveBeenCalledTimes(condition === 'unsafe' ? 0 : 1)
})
