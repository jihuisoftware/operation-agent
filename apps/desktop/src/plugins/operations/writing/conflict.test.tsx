import { webcrypto } from 'node:crypto'

import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { ConflictPanel } from './conflict-panel'
import { writer } from './controller'
import { base, blankDraft, type Draft, fields } from './types'

const saved = vi.hoisted(() => new Map())
vi.mock('./journal', () => ({
  journal: async (key: string, entry: unknown) => saved.set(key, structuredClone(entry))
}))

beforeEach(() => { vi.stubGlobal('crypto', webcrypto) })
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  saved.clear()
})

const initial = { ...blankDraft('notes'), revision: 1, title: '旧标题' }
const remote = { ...initial, title: '另一份标题', revision: 2, copy_guard: 'reviewed' }

async function conflict() {
  const copies = new Map<string, Draft>()

  const rest = vi.fn(async (path: string, opts?: { method: string; body: { request_id: string; local: Draft } }) => {
    if (opts?.method === 'PUT') {throw new Error('409 版本冲突')}

    if (opts?.method === 'POST') {
      const id = opts.body.request_id
      const duplicate = copies.has(id)
      copies.set(id, { ...initial, ...opts.body.local, id, copied_from: 'notes' })

      if (!duplicate) {throw new Error('连接中断')}

      return { id, revision: 1 }
    }

    if (path === base + '/notes') {return remote}

    return copies.get(path.slice(base.length + 1))
  })

  const ctx = { rest } as unknown as PluginContext
  const controller = writer(ctx, 'active', { draft: initial, dirty: false })
  controller.edit({ title: '保留这一份', source_ids: ['first', 'second'] })
  await expect(controller.save()).rejects.toThrow('409')

  return { controller, ctx, copies, rest }
}

it('does not lose typing that arrives during a reload', async () => {
  const { controller, rest } = await conflict()
  let release!: (draft: Draft) => void
  rest.mockImplementationOnce(() => new Promise<Draft>(done => {release = done}))
  const operation = controller.reload({ local: controller.state.get().draft, remote })
  await vi.waitFor(() => expect(release).toBeDefined())
  controller.edit({ title: '载入期间再改一句' })
  release(remote)
  await expect(operation).rejects.toThrow(/已变化/)
  expect(controller.state.get()).toMatchObject({ conflict: true, dirty: true, draft: { title: '载入期间再改一句' } })
  controller.dispose()
})

it('reuses the exact copy request after restart and resolves the original only after checking the copy', async () => {
  const { controller, ctx, copies, rest } = await conflict()
  const local = controller.state.get().draft
  await expect(controller.copy({ local, remote })).rejects.toThrow('连接中断')
  expect(controller.state.get().draft).toBe(local)
  await controller.checkpoint()
  controller.dispose()
  const resumed = writer(ctx, 'active', saved.get('active'))
  await expect(resumed.save()).rejects.toThrow('409')
  const copy = await resumed.copy({ local: resumed.state.get().draft, remote })
  expect(rest.mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(2)
  expect(copies.size).toBe(1)
  expect(fields(copies.get(copy.id)!)).toEqual(fields(local))
  expect(resumed.state.get()).toMatchObject({ draft: remote, dirty: false, conflict: false })
  expect(saved.get('active')).toMatchObject({ dirty: false, pending: undefined })
  resumed.dispose()
})

it('does not clear the original when a returned copy has already been edited', async () => {
  const { controller, copies, rest } = await conflict()
  const review = await controller.compare()
  await expect(controller.copy(review)).rejects.toThrow('连接中断')
  const copy = [...copies.values()][0]
  rest.mockResolvedValueOnce(remote).mockResolvedValueOnce({ id: copy.id, revision: 1 })
    .mockResolvedValueOnce({ ...copy, title: '副本上的后续编辑', revision: 2 })
  await expect(controller.copy(review)).rejects.toThrow(/副本已变化/)
  expect(controller.state.get()).toMatchObject({ conflict: true, dirty: true, draft: review.local })
  controller.dispose()
})

it('rejects a stale comparison before copying or discarding anything', async () => {
  const { controller, copies, rest } = await conflict()
  const review = await controller.compare()
  rest.mockResolvedValueOnce({ ...remote, copy_guard: 'changed' })
  await expect(controller.copy(review)).rejects.toThrow(/后台草稿已变化/)
  rest.mockResolvedValueOnce({ ...remote, revision: 3 })
  await expect(controller.reload(review)).rejects.toThrow(/后台草稿已变化/)
  expect(copies.size).toBe(0)
  expect(controller.state.get().draft.title).toBe('保留这一份')
  controller.dispose()
})

it('compares the local and remote drafts before asking for confirmation and cancels on typing', async () => {
  const { ctx, controller } = await conflict()
  const resolved = vi.fn()
  render(<ConflictPanel act={async fn => { await fn() }} busy={false} controller={controller} ctx={ctx} resolved={resolved} />)
  const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }))
  expect(screen.queryByText('使用后台版本')).toBeNull()
  click('对照两版')
  await screen.findByText(remote.title)
  expect(screen.getByText('保留这一份')).toBeTruthy()
  expect(screen.getByText(/first、second/)).toBeTruthy()
  click('使用后台版本')
  await screen.findByRole('button', { name: '放弃本机修改' })
  act(() => controller.edit({ title: '继续修改' }))
  expect(screen.queryByRole('button', { name: '放弃本机修改' })).toBeNull()
  expect(resolved).not.toHaveBeenCalled()
  click('重新对照')
  await screen.findByText('继续修改')
  click('使用后台版本')
  fireEvent.click(await screen.findByRole('button', { name: '取消' }))
  expect(controller.state.get().dirty).toBe(true)
  click('使用后台版本')
  fireEvent.click(await screen.findByRole('button', { name: '放弃本机修改' }))
  await waitFor(() => expect(resolved).toHaveBeenCalledOnce())
  expect(controller.state.get()).toMatchObject({ draft: remote, conflict: false, dirty: false })
  controller.dispose()
})
