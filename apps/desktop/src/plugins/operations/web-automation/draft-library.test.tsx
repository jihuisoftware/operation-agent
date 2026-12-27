import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import type { Api, Guest } from '../types'

import { DraftLesson } from './draft-lesson'

const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))
const open = () => click('接管并管理草稿规则')

afterEach(cleanup)

function setup(supported = true, history = true) {
  const calls: Record<string, unknown>[] = []
  let actor = 'demo-member'
  let generation = 5
  let delayed: Promise<void> | undefined
  let paused = false
  let removed = false
  let lose = false
  let documentTime = 7
  const inspect = vi.fn(async () => ({ actor, documentTime }))

  const guest = Object.assign(render(<div />).container, {
    getURL: () => 'https://desk.example/',
    executeJavaScript: inspect
  }) as unknown as Guest

  const api = (async (path: string, body: Record<string, unknown>) => {
    if (path === '/policy') {
      return { version: 3 }
    }

    if (path === '/worker/web-check') {
      return {
        generation,
        draft_lesson: 1,
        draft_library: supported ? 1 : undefined,
        draft_history: history ? 1 : undefined
      }
    }

    expect(path).toBe('/worker/draft-lesson')
    calls.push(body)
    await delayed

    if (body.action === 'history') {
      const item = {
        started: '2026-12-23T08:00:00+00:00',
        training: true,
        transfer: 'uncertain',
        public_check: { state: 'matched', observed_at: '2026-12-24T09:00:00+00:00' }
      }

      const filled = { ...item, training: false, transfer: 'filled', public_check: null }

      return {
        total: 11,
        uncertain: 1,
        uncertain_only: body.uncertain_only,
        page: body.page,
        pages: body.uncertain_only ? 1 : 2,
        items: body.page === 2 || body.uncertain_only ? [item] : Array(10).fill(filled)
      }
    }

    if (body.action === 'pause_draft') {
      paused = true
    }

    if (body.action === 'erase_draft') {
      removed = true
    }

    if (lose && body.action !== 'library') {
      throw Error('private-receipt')
    }

    const entry = {
      channel: 'draft',
      version: 4,
      passes: 2,
      blocked: paused,
      previous: true,
      pause: paused ? undefined : 'stop',
      erase: paused ? 'drop2' : 'drop1'
    }

    return { issued: Math.floor(Date.now() / 1000), items: removed ? [] : [entry] }
  }) as Api

  render(
    <DraftLesson
      acquire={vi.fn(async () => true)}
      api={api}
      back={vi.fn()}
      guest={guest}
      home="https://desk.example/"
      release={vi.fn()}
      site={'manual-' + 'b'.repeat(32)}
      worker="desk"
    />
  )

  return {
    calls,
    guest,
    inspect,
    changeActor: () => {
      actor = 'other'
    },
    newLease: () => {
      generation++
    },
    replacePage: () => {
      documentTime++
    },
    loseReceipt: () => {
      lose = true
    },
    delay: (promise: Promise<void>) => {
      delayed = promise
    }
  }
}

it('只通过当前登录账号管理草稿规则，分别确认停用和删除', async () => {
  const { calls } = setup()
  await open()
  await screen.findByText(/版本 4 · 已验证 2\/2 次/)
  expect(screen.getByText(/账号 demo-member/)).toBeTruthy()
  await click('删除草稿字段')
  await click('取消')
  expect(calls).toHaveLength(1)
  await click('停用草稿字段')
  await click('确认停用规则')
  await screen.findByText(/版本 4 · 已停用/)
  expect(screen.queryByRole('button', { name: '停用草稿字段' })).toBeNull()
  await click('删除草稿字段')
  await click('确认删除规则')
  await screen.findByText(/没有已学的草稿规则/)
  expect(calls.map(item => item.action)).toEqual(['library', 'pause_draft', 'erase_draft'])
  expect(calls[1]).toMatchObject({ review: 'stop', channel: 'draft' })
  expect(calls[2]).toMatchObject({ review: 'drop2', channel: 'draft' })
  expect(JSON.stringify(calls)).not.toMatch(/demo-member|desk.example|selector|rule|drafts|option|ticket|body/)
})

it.each(['changeActor', 'newLease', 'replacePage'] as const)('管理确认前发生 %s 时拒绝旧操作', async change => {
  const context = setup()
  await open()
  await click('停用草稿字段')
  context[change]()
  await click('确认停用规则')
  await screen.findByRole('alert')
  expect(context.calls.map(c => c.action)).toEqual(['library'])
  expect(screen.queryByRole('button', { name: '删除草稿字段' })).toBeNull()
})

it('切换网页时关闭确认框，迟到的查看结果不能恢复旧管理入口', async () => {
  const { guest, calls, delay } = setup()
  await open()
  await click('删除草稿字段')
  await screen.findByRole('button', { name: '确认删除规则' })
  fireEvent(guest, new Event('did-start-navigation'))
  expect(screen.queryByRole('button', { name: '确认删除规则' })).toBeNull()
  let resolve!: () => void

  const wait = new Promise<void>(r => {
    resolve = r
  })

  delay(wait)
  await open()
  await vi.waitFor(() => expect(calls).toHaveLength(2))
  fireEvent(guest, new Event('did-navigate-in-page'))
  await act(async () => {
    resolve()
    await wait
  })
  expect(screen.queryByRole('region', { name: '已学草稿规则' })).toBeNull()
  expect(calls.map(c => c.action)).toEqual(['library', 'library'])
})

it('撤销响应丢失后只允许重新读取状态，不自动重发', async () => {
  const { loseReceipt, calls } = setup()
  await open()
  await click('停用草稿字段')
  loseReceipt()
  await click('确认停用规则')
  await screen.findByText(/变更结果未确认/)
  expect(screen.queryByText(/private-receipt/)).toBeNull()
  await open()
  await screen.findByText(/版本 4 · 已停用/)
  expect(calls.map(c => c.action)).toEqual(['library', 'pause_draft', 'library'])
})

it('后台缺少草稿管理能力时不读取网页', async () => {
  const { calls, inspect } = setup(false)
  await open()
  await screen.findByText(/当前后台还不支持独立管理草稿规则/)
  expect(calls).toHaveLength(0)
  expect(inspect).not.toHaveBeenCalled()
})

it('读取期间网站无导航切换身份时不展示原用户的管理信息', async () => {
  const { changeActor, calls, delay } = setup()
  let resolve!: () => void

  const pending = new Promise<void>(r => {
    resolve = r
  })

  delay(pending)
  await open()
  await vi.waitFor(() => expect(calls).toHaveLength(1))
  changeActor()
  await act(async () => {
    resolve()
    await pending
  })
  await screen.findByRole('alert')
  expect(screen.queryByRole('region', { name: '已学草稿规则' })).toBeNull()
  expect(screen.queryByText(/demo-member/)).toBeNull()
})

it('没有规则仍可按需核对填写记录，公开页一致也不把未确认改成已发布', async () => {
  const { calls } = setup()
  await open()
  await click('删除草稿字段')
  await click('确认删除规则')
  await screen.findByText(/没有已学的草稿规则/)
  expect(calls.map(row => row.action)).toEqual(['library', 'erase_draft'])
  fireEvent.click(screen.getByRole('button', { name: '查看填写记录' }))
  await screen.findByText(/共 11 条.*未确认 1 条/)
  expect(screen.getAllByText(/已读回文字/)).toHaveLength(10)
  await click('下一页')
  await screen.findByText(/第 2 页/)
  expect(screen.getByText(/训练稿.*填写未确认/)).toBeTruthy()
  expect(screen.getByText(/公开页的标题、正文、署名均一致/)).toBeTruthy()
  expect(screen.queryByText(/已发布成功/)).toBeNull()
  await click('只看填写未确认')
  await screen.findByRole('button', { name: '查看全部记录' })
  expect(screen.queryByRole('button', { name: '下一页' })).toBeNull()
  expect(calls.map(r => r.action)).toEqual(['library', 'erase_draft', 'history', 'history', 'history'])
  expect(calls.at(-1)).toMatchObject({ page: 1, uncertain_only: true })
  expect(JSON.stringify(calls.slice(2))).not.toMatch(/review|ticket|option|demo-member|desk.example|drafts/)
})

it('填写记录等待期间切换账号后不显示过期的结果', async () => {
  const { calls, delay, changeActor } = setup()
  await open()
  await screen.findByRole('region', { name: '已学草稿规则' })
  let resume!: () => void

  const pending = new Promise<void>(r => {
    resume = r
  })

  delay(pending)
  fireEvent.click(screen.getByRole('button', { name: '查看填写记录' }))
  await vi.waitFor(() => expect(calls).toHaveLength(2))
  changeActor()
  await act(async () => {
    resume()
    await pending
  })
  await screen.findByRole('alert')
  expect(screen.queryByText(/已读回文字/)).toBeNull()
  expect(screen.queryByRole('region', { name: '已学草稿规则' })).toBeNull()
})

it('支持旧版规则管理但不提供填写记录的后台仍可正常管理', async () => {
  const { calls } = setup(true, false)
  await open()
  await screen.findByRole('button', { name: '停用草稿字段' })
  expect(screen.queryByRole('button', { name: '查看填写记录' })).toBeNull()
  expect(calls.map(c => c.action)).toEqual(['library'])
})
