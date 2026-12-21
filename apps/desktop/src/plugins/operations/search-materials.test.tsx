import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { SearchSchedule, type SearchTiming } from './search-schedule'
import type { Guest } from './types'

afterEach(cleanup)

const row = {
  id: 'a'.repeat(64), title: '山茶观察', excerpt: '原文内容', day: '2026-12-20', url: 'https://books.example/post/tea',
  times: ['09:00', '09:30'], shares: 2, selected: false, review: 'b'.repeat(64)
}

const day = '2026-12-22'

const timing: SearchTiming = {
  zone:'Asia/Shanghai', day, start:'08:00', end:'22:00', slots:['09:00'], review:'c'.repeat(64),
  booking:{ id:'group', at:'10:00', due:1, day, state:'success', matched:true }
}

function mount() {
  const guest = Object.assign(new EventTarget(), {loadURL: vi.fn(), getURL: () => 'https://books.example/'}) as unknown as Guest

  const api = vi.fn(async (action: string, _fields: Record<string, unknown>) => ({
    revision: 3, materials: action === 'schedule_sources' ? [row] : [{...row, selected:true, review:'d'.repeat(64)}]
  }))

  const failed = vi.fn()

  function panel(value: SearchTiming) {
    return <SearchSchedule api={api} busy={false} guest={guest} origin="https://books.example" pause={vi.fn()}
      revision={3} rule={{ path:'/find', parameter:'q', layout:'article' }} run={vi.fn()} task={action => void action({guest, site:'book', origin:'https://books.example', assertCurrent:vi.fn()}).catch(failed)}
      timing={value}
      update={vi.fn()} word="" />
  }

  const view = render(panel(timing))

  return { api, guest, failed, show: (value:SearchTiming) => view.rerender(panel(value)) }
}

it('opens saved material on demand and confirms pinning the exact edition, without visiting the page', async () => {
  const { api, guest } = mount()

  expect(api).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name:'查看本组已入库资料' }))
  await screen.findByText(row.title)
  expect(screen.getByText(/09:00、09:30/).textContent).toContain('手机分享 2 次')
  expect(screen.getByText('原文内容')).toBeTruthy()
  expect(screen.queryByRole('link')).toBeNull()
  fireEvent.click(screen.getByText('加入长期素材'))
  expect(screen.getByRole('dialog').textContent).toContain(row.day)
  fireEvent.click(screen.getByRole('button', { name:'取消' }))
  expect(api).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByText('加入长期素材'))
  fireEvent.click(screen.getByRole('button', { name:'确认长期复用' }))
  await screen.findByText('取消长期复用')
  expect(api.mock.calls).toEqual([
    ['schedule_sources', {id:'group',revision:3}],
    ['schedule_pin', {id:'group',revision:3,source:row.id,review:row.review,enabled:true}]
  ])
  expect(guest.loadURL).not.toHaveBeenCalled()
})

it('drops a pending selection on page change and never shows the previous group after switching', async () => {
  const {api, guest, show} = mount()
  fireEvent.click(screen.getByText('查看本组已入库资料'))
  fireEvent.click(await screen.findByText('加入长期素材'))
  act(() => guest.dispatchEvent(new Event('did-start-navigation')))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(screen.queryByText(row.title)).toBeNull()
  show({...timing, booking:{...timing.booking!, id:'other', matched:false}})
  expect(screen.queryByText('查看本组已入库资料')).toBeNull()
  expect(api).toHaveBeenCalledTimes(1)
})
