import { createHash, webcrypto } from 'node:crypto'

import type { PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { writer } from './controller'
import { WritingPanels } from './panels'
import { blankDraft } from './types'

vi.mock('./journal', () => ({ journal: vi.fn(async () => undefined) }))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const asset = createHash('sha256').update('original').digest('hex')
const submit = '/content/writing-drafts/notes/confirm-image'

function setup(legacy = false) {
  vi.stubGlobal('crypto', webcrypto)

  const draft = { ...blankDraft('notes'), title: '山林', revision: 2, cover_asset_id: asset,
    document: { type: 'doc', content: ['second', asset, 'third'].map(assetId => ({ type: 'image', attrs: { assetId } })) } }

  let confirmed = false

  const rest = vi.fn(async (path: string, _options?: unknown) => {
    if (path.startsWith('/content/editor-options')) {
      if (legacy) { return { sources: [] } }

      return { sources: [], image_review: { revision: 2, items: [
        confirmed ? { id: asset, state: 'confirmed' } : { id: asset, state: 'unconfirmed', name: '林.png', proof: 'token' },
        { id: 'second', state: 'revoked' }, { id: 'third', state: 'missing' }
      ] } }
    }

    if (path === submit) {
      confirmed = true

      return { id: asset }
    }

    return { item: null }
  })

  const ctx = { rest } as unknown as PluginContext
  const controller = writer(ctx, 'local', { draft, dirty: false })

  render(<WritingPanels controller={controller} ctx={ctx} />)
  fireEvent.click(screen.getByText(/正文图片与封面选择/))

  return { rest, controller, draft }
}

async function select(raw: string) {
  const input = await screen.findByLabelText('选择第 1 张原图')
  fireEvent.change(input, { target: { files: [new File([raw], '街景.png', { type: 'image/png' })] } })
}

it('confirms one matching original without replacing cover, inserting another image or saving the draft', async () => {
  const { controller, rest, draft } = setup()

  try {
    await select('original')
    expect(screen.getByText(/第 2 张.*已撤回/)).toBeTruthy()
    expect(screen.getByText(/第 3 张.*未找到/)).toBeTruthy()
    expect(screen.getAllByLabelText(/选择第 .* 张原图/)).toHaveLength(1)
    expect(rest.mock.calls.some(([path]) => path === submit)).toBe(false)
    fireEvent.click(await screen.findByRole('button', { name: '确认授权这张图' }))
    await waitFor(() => expect(rest).toHaveBeenCalledWith(submit, {
      method: 'POST', body: { authorized: true, asset_id: asset, expected_revision: 2, proof: 'token',
        name: '街景.png', data: btoa('original') }
    }))
    await screen.findByText(/第 1 张.*已授权/)
    expect(rest.mock.calls.filter(([path]) => path === submit)).toHaveLength(1)
    expect(controller.state.get()).toMatchObject({ draft, dirty: false })
  } finally {
    controller.dispose()
  }
})

it('keeps an unrelated file local and can cancel the matching confirmation', async () => {
  const { controller, rest } = setup()

  try {
    await select('wrong')
    await screen.findByText(/与草稿原图不一致/)
    await select('original')
    fireEvent.click(await screen.findByRole('button', { name: '取消' }))
    expect(rest.mock.calls.some(([, options]) => options)).toBe(false)
    expect(controller.state.get().dirty).toBe(false)
  } finally {
    controller.dispose()
  }
})

it('discards an open confirmation when the editor changes', async () => {
  const { controller, rest } = setup()

  try {
    await select('original')
    await screen.findByRole('button', { name: '确认授权这张图' })
    act(() => controller.edit({ title: '已经修改' }))
    expect(screen.queryByRole('button', { name: '确认授权这张图' })).toBeNull()
    expect(rest.mock.calls.some(([path]) => path === submit)).toBe(false)
  } finally {
    controller.dispose()
  }
})

it('keeps the ordinary cover selector usable with a backend predating image review', async () => {
  const { controller } = setup(true)

  try {
    await screen.findByText(/当前后台不支持逐张核对/)
    expect(screen.queryByLabelText(/选择第 .* 张原图/)).toBeNull()
    fireEvent.click(screen.getAllByRole('button', { name: '设为封面' })[1])
    expect(controller.state.get().draft.cover_asset_id).toBe('second')
  } finally {
    controller.dispose()
  }
})
