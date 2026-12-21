import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { WritableAtom } from 'nanostores'
import { afterEach, expect, it, vi } from 'vitest'

import { ActionInspector } from './action-inspector'
import { EvidenceStorage } from './evidence-storage'

vi.mock('@hermes/plugin-sdk', async importOriginal => {
  const sdk = await importOriginal<Record<string, unknown>>()
  const { atom } = await import('nanostores')

  return { ...sdk, host: { state: { requestOwner: atom({ connectionId: 'local', profile: 'work' }) }, navigate: vi.fn() } }
})
const owner = host.state.requestOwner as WritableAtom<{ connectionId: string; profile: string }>
afterEach(() => { cleanup(); owner.set({ connectionId: 'local', profile: 'work' }); vi.restoreAllMocks() })

const detail = {
  issue: { kind: 'mismatch', title: '内容不一致', help: '先核对差异，不重复发布' },
  tracking: { state: 'active', attempts: 1, next_check_at: '2026-11-01T12:00:00Z' },
  snapshot: { account_id: 'me', policy_version: 2, content: { title: '批准标题', body: '批准正文' }, assets: [{ id: 'cover', name: '封面.png' }], sources: [] },
  manual_history: [{ id: 'human', actor: '本机操作员', at: '2026-11-01T10:00:00Z', state: 'published', evidence: '人工核对证据', previous_result: { url: 'https://example.org/note' } }]
}

it.each(['publish', 'comment'])('requires a fresh operator confirmation to stop a lost %s preparation', async kind => {
  let stopped = false

  const rest = vi.fn(async (path: string, options: {method?: string; body?: unknown}) => {
    if (options.method === 'POST') {
      expect(path).toBe('/actions/a/stop-preparation')
      expect(options.body).toEqual({review: 'original'})
      stopped = true

      return {result: true}
    }

    return {...detail, state: stopped ? 'blocked' : 'executing', lost_window: stopped ? null : {fence: 42, review: 'original'},
      write_attempts: [{ generation: 1, fence: 42, operator_stopped: stopped, permits: [], receipts: [] }]}
  })

  const refresh = vi.fn(async () => {})
  render(<ActionInspector ctx={{ rest } as unknown as PluginContext} refresh={refresh} row={{id:'a', kind, state:'executing'}} />)
  fireEvent.click(await screen.findByRole('button', {name:'结束本次准备'}))
  expect(screen.getByRole('dialog').textContent).toContain('42')
  expect(stopped).toBe(false)
  fireEvent.click(screen.getByRole('button', {name:'确认结束准备'}))
  await waitFor(() => expect(refresh).toHaveBeenCalledOnce())
  await waitFor(() => expect(screen.queryByRole('button', {name:'结束本次准备'})).toBeNull())
  fireEvent.click(screen.getByText(/提交许可与回执/))
  expect(screen.getByText(/操作员已结束准备/)).toBeTruthy()
  expect(screen.queryByText('尚未收到执行回执')).toBeNull()
})

it('keeps the submission barrier visible without a stop button when the result is uncertain', async () => {
  const rest = vi.fn(async () => ({...detail, state:'executing', lost_window:{fence:31, review:null}}))
  render(<ActionInspector ctx={{rest} as unknown as PluginContext} refresh={async () => {}} row={{id:'a', kind:'publish', state:'executing'}} />)
  await screen.findByText(/无法排除已经提交/)
  expect(screen.queryByRole('button', {name:'结束本次准备'})).toBeNull()
  expect(screen.queryByRole('button', {name:'重新发布'})).toBeNull()
})

it('keeps phone shares separate from web counts and withdraws just the selected share', async () => {
  const observed_at = '2026-12-19T08:20:00Z'

  const share = { id: 's1', phone: 1, source: 'share', shared_at: observed_at, observed_at: null,
    received_at: observed_at, counts: { comments: 14, likes: 0 } }

  const rest = vi.fn(async (path: string) => {
    if (path.endsWith('/withdraw-sample')) { return { result: { state: 'withdrawn' } } }

    return { ...detail, state: 'published', web_metrics: { note_id: 'a'.repeat(24), status: 'measured',
      samples: [{ observed_at, counts: { comments: 12 } }], phone_shares: [share] } }
  })

  render(<ActionInspector ctx={{ rest } as unknown as PluginContext} refresh={async () => {}}
    row={{ id: 'post', kind: 'publish', state: 'published', result: '{}' }} />)
  await screen.findByText(/手机 1 · 分享计数/)
  expect(screen.getByText(/采样时间未注明/)).toBeTruthy()
  expect(screen.getByText(/评论 12/)).toBeTruthy()
  expect(screen.getByText(/评论 14/)).toBeTruthy()
  expect(screen.queryByText(/评论 26/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '撤回这条分享' }))
  expect(rest.mock.calls.every(([path]) => path.endsWith('/detail'))).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: '确认撤回' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/actions/post/withdraw-sample',
    { method: 'POST', owner: { connectionId: 'local', profile: 'work' }, body: { id: 's1' } }))
})

it('samples a published note once and distinguishes an unavailable counter from a visible zero', async () => {
  const note_id = 'a'.repeat(24)
  let pending = false

  const rest = vi.fn(async (path: string) => {
    if (path.endsWith('/sample')) {
      pending = true

      return { result: { status: 'queued' } }
    }

    return { ...detail, state: 'published', web_metrics: { note_id, status: pending ? 'queued' : 'measured',
      samples: [{ observed_at: '2026-12-19T08:20:00Z', counts: { likes: 0, comments: 42 } }] } }
  })

  render(<ActionInspector ctx={{ rest } as unknown as PluginContext} refresh={async () => {}}
    row={{ id: 'post', kind: 'publish', state: 'published', result: '{}' }} />)
  const button = await screen.findByRole('button', { name: '读取公开数据' })
  expect(screen.getByText(/点赞 0 · 收藏 未读到 · 评论 42/)).toBeTruthy()
  expect(rest.mock.calls.every(([path]) => path.endsWith('/detail'))).toBe(true)
  fireEvent.click(button)
  await screen.findByText(/已排队读取/)
  expect(rest).toHaveBeenCalledWith('/actions/post/sample', { method: 'POST', owner: { connectionId: 'local', profile: 'work' }, body: { note_id } })
  expect((screen.getByRole('button', { name: '读取公开数据' }) as HTMLButtonElement).disabled).toBe(true)
})

it('shows the grant separately from uncertain and late receipts with no resubmit on unknown', async () => {
  const rest = vi.fn(async () => ({ ...detail, state: 'unknown', can_retry: false, write_attempts: [{
    generation: 2, fence: 7, permits: [{ operation: 'publish.post', consumed: 100 }],
    receipts: [{ outcome: 'unknown', received: 105 }, { outcome: 'submitted', received: 120 }]
  }] }))

  render(<ActionInspector ctx={{ rest } as unknown as PluginContext} refresh={async () => {}}
    row={{ id: 'original', kind: 'publish', state: 'unknown', result: '{}' }} />)
  fireEvent.click(await screen.findByText(/提交许可与回执/))
  expect(screen.getByText(/执行序号 7/)).toBeTruthy()
  expect(screen.getByText(/已发放一次性许可/)).toBeTruthy()
  expect(screen.getByText(/结果未知 ·/)).toBeTruthy()
  expect(screen.getByText(/已提交，待平台核对/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: '重新发布' })).toBeNull()
})

it.each([true, false])('offers comment readback only with an original baseline (%s)', async available => {
  const rest = vi.fn(async () => ({ ...detail, state: 'unknown', can_check_comment: available,
    issue: { kind: 'pending', title: '请核对原评论', help: '原帖下的同文评论仍需核对' }, snapshot: null }))

  render(<ActionInspector ctx={{ rest } as unknown as PluginContext} refresh={async () => {}}
    row={{ id: 'comment', kind: 'comment', state: 'unknown', result: '{}' }} />)
  await screen.findByText('请核对原评论')
  expect(Boolean(screen.queryByRole('button', { name: '立即核对（不重发）' }))).toBe(available)
  expect(screen.queryByRole('button', { name: '重新发布' })).toBeNull()
  expect(screen.queryByText('最终稿与内容对比')).toBeNull()
})

it('previews the frozen manuscript lazily and only requests read-only verification', async () => {
  let queued = false

  const rest = vi.fn(async (path: string) => {
    if (path.endsWith('/check')) { queued = true;

 return { command_id: 'review' } }

    if (path.includes('/images/')) { return { name: 'cover.png', data: 'aW1hZ2U=' } }

    return { ...detail, tracking: { ...detail.tracking, state: queued ? 'queued' : 'active' } }
  })

  render(<ActionInspector ctx={{ rest } as unknown as PluginContext} refresh={async () => {}} row={{ id: 'action', kind: 'publish', state: 'submitted', result: JSON.stringify({ actual: { title: '实际标题', body: '实际正文' } }) }} />)
  await screen.findByText('内容不一致')
  expect(rest.mock.calls.some(([path]) => path.includes('/images/'))).toBe(false)
  fireEvent.click(screen.getByText('最终稿与内容对比'))
  await screen.findByText('批准标题')
  expect(screen.getByText('实际标题')).toBeTruthy()
  await screen.findByAltText('内容核对图片')
  fireEvent.click(screen.getByRole('button', { name: '立即核对（不重发）' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/actions/action/check', { method: 'POST', owner: { connectionId: 'local', profile: 'work' } }))
  await screen.findByText(/只读核对已排队/)
  expect((screen.getByRole('button', { name: '立即核对（不重发）' }) as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByText('人工核对历史（1）'))
  expect(screen.getByText('人工核对证据')).toBeTruthy()
})

it('retries with an explicit empty body so the action route accepts it', async () => {
  const rest = vi.fn(async (path: string) => path.endsWith('/retry') ? { result: 'command' } : { ...detail, can_retry: true })
  render(<ActionInspector ctx={{ rest } as unknown as PluginContext} refresh={async () => {}} row={{ id: 'failed', kind: 'publish', state: 'failed', result: JSON.stringify({}) }} />)
  fireEvent.click(await screen.findByRole('button', { name: '重新发布' }))
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/actions/failed/retry', { method: 'POST', body: {}, timeoutMs: expect.any(Number), owner: { connectionId: 'local', profile: 'work' } }))
})

it('discards a late detail response after changing Profile', async () => {
  let finish!: (value: unknown) => void
  const rest = vi.fn().mockImplementationOnce(() => new Promise(resolve => { finish = resolve })).mockResolvedValue({ ...detail, issue: { ...detail.issue, title: '新配置' } })
  render(<ActionInspector ctx={{ rest } as unknown as PluginContext} refresh={async () => {}} row={{ id: 'same-id', state: 'submitted' }} />)
  await waitFor(() => expect(rest).toHaveBeenCalledTimes(1))
  act(() => owner.set({ connectionId: 'local', profile: 'other' }))
  await screen.findByText('新配置')
  await act(async () => finish(detail))
  expect(screen.queryByText('内容不一致')).toBeNull()
})

it('saves retention selection before cleanup and reports protected evidence', async () => {
  let settings = { days: 30, automatic: false }
  const stats = () => ({ settings, database_bytes: 20000, reusable_bytes: 1000, categories: [{ kind: 'browser_evidence', count: 2, bytes: 500 }] })

  const rest = vi.fn(async (path: string, options?: { method?: string; body?: typeof settings }) => {
    if (options?.method === 'PUT') { settings = options.body!;

 return settings }

    if (path.endsWith('/estimate')) { return { token: 'revision', steps: 2, screenshots: 1, bytes: 450, asset_bytes: 0 } }

    return path.endsWith('/cleanup') ? { ...stats(), steps_deleted: 2, screenshots_deleted: 1 } : stats()
  })

  render(<EvidenceStorage ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(screen.getByText('日志与截图存储管理'))
  await screen.findByText(/数据库占用/)
  fireEvent.change(screen.getByLabelText('证据保留期限'), { target: { value: '7' } })
  expect((screen.getByRole('button', { name: '查看空间与清理预览' }) as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByRole('button', { name: '保存保留设置' }))
  await screen.findByText('保留设置已保存')
  fireEvent.click(screen.getByRole('button', { name: '查看空间与清理预览' }))
  fireEvent.click(await screen.findByRole('button',{name:'确认清理到期记录'}))
  await screen.findByText(/已清理 2 条过期步骤和 1 张截图/)
  expect(settings).toEqual({ days: 7, automatic: false })
})

it('offers a one-time read on a manually failed publication only after a click', async () => {
  let requested = false

  const rest = vi.fn(async (path: string) => {
    if (path.endsWith('/check')) {
      requested = true

      return { command_id: 'verification' }
    }

    return { ...detail, state: 'confirmed_not_published', tracking: { state: requested ? 'queued' : 'manual' } }
  })

  render(<ActionInspector ctx={{ rest } as unknown as PluginContext} refresh={async () => {}} row={{
    id: 'manual', kind: 'publish', state: 'confirmed_not_published', result: {}
  }} />)
  const button = await screen.findByRole('button', { name: '立即核对（不重发）' })
  expect(requested).toBe(false)
  fireEvent.click(button)
  await waitFor(() => expect((button as HTMLButtonElement).disabled).toBe(true))
  expect(rest.mock.calls.filter(([path]) => path.endsWith('/check'))).toHaveLength(1)
  expect(rest.mock.calls.some(([path]) => path.endsWith('/retry'))).toBe(false)
})

it('separates visual matches from historical references and keeps the manuscript image position', async () => {
  const rest = vi.fn(async (path: string) => path.includes('/images/') ? { name: 'cover.png', data: 'aW1hZ2U=' } : detail)

  const comparisons = [
    { asset_id: 'second', position: 2, similarity: 0.9987, method: 'visual', reference_only: false },
    { asset_id: 'third', position: 3, similarity: 0.9999, reference_only: true, reason: '局部亮度或颜色差异过大' },
    { asset_id: 'old', similarity: 1, pixels_equal: true, reference_only: true }
  ]

  const result = JSON.stringify({ checks: { images: { comparisons } } })

  render(<ActionInspector ctx={{ rest } as unknown as PluginContext} refresh={async () => {}} row={{ id: 'action', kind: 'publish', state: 'submitted', result }} />)
  fireEvent.click(await screen.findByText('最终稿与内容对比'))
  expect(await screen.findByText(/图片 2 · 视觉核对通过/)).toBeTruthy()
  expect(screen.getByText(/图片 3 · 仅作人工参考.*局部亮度或颜色差异过大/)).toBeTruthy()
  expect(screen.getByText(/仅作人工参考.*解码像素相同/)).toBeTruthy()
})
it('resumes only future publications after reviewing the button without retrying the draft', async () => {
  const rest = vi.fn(async (path: string) => path.endsWith('/resume-publishing')
    ? { result: true }
    : { ...detail, state: 'blocked', can_retry: true, publish_hold: { pending: false, review: 'post' } })

  render(<ActionInspector ctx={{ rest } as unknown as PluginContext} refresh={async () => {}}
    row={{ id: 'post', state: 'blocked', kind: 'publish' }} />)
  const button = await screen.findByRole('button', { name: '恢复后续图文发布' })
  expect((button as HTMLButtonElement).disabled).toBe(true)
  expect(screen.queryByRole('button', { name: '重新发布' })).toBeNull()
  fireEvent.click(screen.getByRole('checkbox', { name: /已核对图文编辑页的发布控件和稿件预览/ }))
  fireEvent.click(button)
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/actions/post/resume-publishing', expect.objectContaining({
    method: 'POST', body: { review: 'post' }
  })))
  expect(rest.mock.calls.some(([path]) => path.endsWith('/retry'))).toBe(false)
})

it('requires a separate review to resume future comments and never repeats the held action', async () => {
  const rest = vi.fn(async (path: string) => path.endsWith('/resume-comments')
    ? { result: true }
    : { ...detail, state: 'blocked', comment_hold: { pending: false, review: 'first' } })

  render(<ActionInspector ctx={{ rest } as unknown as PluginContext} refresh={async () => {}}
    row={{ id: 'old', state: 'blocked', kind: 'comment' }} />)
  const button = await screen.findByRole('button', { name: '恢复后续主动评论' })
  expect((button as HTMLButtonElement).disabled).toBe(true)
  fireEvent.click(screen.getByRole('checkbox', { name: /已核对原帖的评论输入框和发送控件/ }))
  fireEvent.click(button)
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/actions/old/resume-comments', expect.objectContaining({
    method: 'POST', body: { review: 'first' }
  })))
  expect(rest.mock.calls.some(([path]) => path.endsWith('/retry'))).toBe(false)
})

it('only shows reconciliation while the old comment outcome is unknown', async () => {
  const rest = vi.fn(async () => ({ ...detail, state: 'unknown', can_check_comment: true,
    comment_hold: { pending: true, review: null } }))

  render(<ActionInspector ctx={{ rest } as unknown as PluginContext} refresh={async () => {}}
    row={{ id: 'old', state: 'unknown', kind: 'comment' }} />)
  expect(await screen.findByText(/主动评论已暂停/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: '恢复后续主动评论' })).toBeNull()
  expect(screen.getByRole('button', { name: '立即核对（不重发）' })).toBeTruthy()
})
