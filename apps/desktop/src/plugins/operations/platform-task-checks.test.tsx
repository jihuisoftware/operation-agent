import { host, type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { PlatformTaskChecks } from './platform-task-checks'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const owner = { profile: 'studio', connectionId: 'local' }
const scope = { business_id: 'biz', topic_id: 'a' }
const at = '2026-12-30T00:00:00Z'

const sample = {
  worker_online: true,
  enabled: true,
  held: false,
  replies: true,
  platforms: [
    {
      site: 'weibo',
      name: '微博',
      verified_account: true,
      distribution: true,
      inbox: 'selected',
      drafts: false,
      receipts: [
        { intent: 'site.publish', state: 'unknown', at },
        { intent: 'notifications.read', state: 'partial', at }
      ]
    },
    {
      site: 'manual-abc',
      name: '茶园',
      verified_account: true,
      distribution: true,
      inbox: 'changed',
      drafts: false,
      receipts: [{ intent: 'site.editor.inspect', state: 'blocked', editor: 'occupied', at }]
    }
  ]
}

it('只在请求时读取本主题回执，分开显示部分收件、未决提交和编辑页已有文字', async () => {
  const rest = vi.fn(async () => sample)
  const navigate = vi.spyOn(host, 'navigate').mockImplementation(() => {})
  render(<PlatformTaskChecks ctx={{ rest } as unknown as PluginContext} owner={owner} scope={scope} topic="茶" />)
  expect(rest).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '核对网页任务' }))
  const weibo = within(await screen.findByRole('group', { name: '微博' }))
  expect(weibo.getByText(/只收到部分栏目/)).toBeTruthy()
  expect(weibo.getByText(/待核对，勿重复提交/)).toBeTruthy()
  expect(screen.getByText(/页面已有输入或素材/)).toBeTruthy()
  expect(screen.getByText(/收件账号需重新核对/)).toBeTruthy()
  expect(rest).toHaveBeenCalledExactlyOnceWith('/platforms/task-checks?business_id=biz&topic_id=a', { owner })
  fireEvent.click(weibo.getByRole('button', { name: '查看分发记录' }))
  expect(navigate).toHaveBeenCalledExactlyOnceWith(
    '/content?tab=distribution&platform=weibo&business_id=biz&topic_id=a'
  )
  expect(rest).toHaveBeenCalledTimes(1)
})

it('切换主题时丢弃上个主题的迟到结果', async () => {
  let finish!: (data: typeof sample) => void

  const ctx = {
    rest: () =>
      new Promise(resolve => {
        finish = resolve
      })
  } as unknown as PluginContext

  const view = render(<PlatformTaskChecks ctx={ctx} owner={owner} scope={scope} topic="茶" />)
  fireEvent.click(screen.getByRole('button', { name: '核对网页任务' }))
  view.rerender(<PlatformTaskChecks ctx={ctx} owner={owner} scope={{ ...scope, topic_id: 'b' }} topic="咖啡" />)
  finish(sample)
  await screen.findByRole('button', { name: '核对网页任务' })
  expect(screen.queryByText('茶园')).toBeNull()
})
