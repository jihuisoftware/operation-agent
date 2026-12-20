import type { PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { writer } from './controller'
import { WritingPanels } from './panels'
import { blankDraft } from './types'

vi.mock('./journal', () => ({ journal: vi.fn(async () => undefined) }))
afterEach(cleanup)

function setup() {
  const review = {
    sources: [{ id: 'base', title: '路线介绍' }, { id: 'more', title: '补充材料' }],
    required_source_ids: ['base', 'hidden'],
    missing_source_ids: ['hidden', 'removed']
  }

  const rest = vi.fn(async (path: string) => path.startsWith('/content/editor-options') ? review : { item: null })
  const ctx = { rest } as unknown as PluginContext

  const draft = { ...blankDraft('edit'), revision: 2, title: '路线说明', source_ids: ['removed', 'more'],
    origin: { kind: 'derived', content_id: 'post' } }

  const controller = writer(ctx, 'test', { draft, dirty: false })

  render(<WritingPanels controller={controller} ctx={ctx} />)
  fireEvent.click(screen.getByText('原创与来源'))

  return { controller, rest, review }
}

it('keeps inherited citations visible and allows removing only an unavailable optional citation', async () => {
  const { controller, rest } = setup()

  try {
    const required = await screen.findByRole('checkbox', { name: /路线介绍/ })
    expect((required as HTMLInputElement).checked).toBe(true)
    expect((required as HTMLInputElement).disabled).toBe(true)
    expect(rest).toHaveBeenCalledWith('/content/editor-options?draft_id=edit')
    expect(screen.getByText(/1 条原稿来源已不可用/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '移除 1 条失效引用' }))
    expect(controller.state.get().draft.source_ids).toEqual(['more'])
    expect(screen.queryByRole('button', { name: /移除/ })).toBeNull()
    expect(screen.getByText(/1 条原稿来源已不可用/)).toBeTruthy()
  } finally {
    controller.dispose()
  }
})

it('rechecks restored sources without modifying the manuscript', async () => {
  const { controller, review } = setup()

  try {
    await screen.findByText(/1 条原稿来源已不可用/)
    review.missing_source_ids = []
    review.sources.push({ id: 'hidden', title: '恢复的原稿来源' }, { id: 'removed', title: '恢复的补充来源' })
    fireEvent.click(screen.getByRole('button', { name: '刷新来源' }))
    const restored = await screen.findByRole('checkbox', { name: /恢复的原稿来源/ })
    expect((restored as HTMLInputElement).disabled).toBe(true)
    expect(screen.queryByRole('button', { name: /移除/ })).toBeNull()
    expect(controller.state.get().dirty).toBe(false)
  } finally {
    controller.dispose()
  }
})
