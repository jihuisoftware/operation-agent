import { host, type PluginContext } from '@hermes/plugin-sdk'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { Editor, type JSONContent } from '@tiptap/core'
import { TableKit } from '@tiptap/extension-table'
import StarterKit from '@tiptap/starter-kit'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { $workspaces, ownerKey } from '../workspace-state'

import { writer } from './controller'
import { WritingPage } from './page'
import { WritingSources } from './sources'
import { blankDraft } from './types'

vi.mock('./journal', () => ({ journal: vi.fn(async () => undefined) }))
// jsdom has no layout engine. Leave ProseMirror's selection and scroll behavior in place.
beforeEach(() => {
  const rect = new DOMRect(0, 0, 1, 1)
  const prototype = Range.prototype

  Object.defineProperties(prototype, {
    getClientRects: { value: () => [rect], configurable: true },
    getBoundingClientRect: { value: () => rect, configurable: true }
  })

  return () => {
    Reflect.deleteProperty(prototype, 'getClientRects')
    Reflect.deleteProperty(prototype, 'getBoundingClientRect')
  }
})
afterEach(() => {
  cleanup()
  $workspaces.set({})
})

function paragraph(text: string) {
  return { type: 'paragraph', content: [{ type: 'text', text }] }
}

it('does not overwrite the original on a stale confirmation or carry the phone excerpts into the request', async () => {
  const draft = { ...blankDraft('revised'), revision: 3, title: '新标题', document: { type: 'doc', content: [paragraph('新正文')] },
    origin: { kind: 'original', content_id: 'post', content_revision: 'parent' }, policy_version: 5 }

  const initial = { version: 'first', items: [{ line: 0, reason: '调整语气', original: '原来的标题' }] }
  let feedback = initial

  const rest = vi.fn(async (path: string, options?: { body: Record<string, unknown> }) => {
    if (path.includes('/editor-options')) {return { sources: [] }}

    if (path.endsWith('/submit') && options) {return { content_id: 'post', content_revision: 'next' }}

    if (path.includes('/writing-drafts/revised')) {
      return { ...draft, submission_target: { state: 'current', title: '原来的标题', revision: 'parent',
        ...(path.endsWith('?review_changes=true') ? { feedback } : {}) } }
    }

    return { item: null }
  })

  const updates = () => rest.mock.calls.filter(([path]) => path.endsWith('/submit'))
  const confirm = () => screen.getByRole('button', { name: '确认更新原文章' }) as HTMLButtonElement

  $workspaces.set({ [ownerKey(host.state.requestOwner.get())]: { selected: { business_id: 'shop', topic_id: 'travel' } } })
  render(<MemoryRouter initialEntries={['/create?draft=revised']}>
    <WritingPage ctx={{ rest } as unknown as PluginContext} />
  </MemoryRouter>)
  fireEvent.click(await screen.findByRole('button', { name: '提交审核' }))
  const checked = await screen.findByLabelText('已核对原稿上的手机建议')
  expect(screen.getByText('原来的标题')).toBeTruthy()
  expect(confirm().disabled).toBe(true)
  expect(updates()).toHaveLength(0)
  fireEvent.click(checked)
  feedback = { version: 'second', items: [...initial.items, { line: 3, reason: '核对事实', original: '新的原稿标记' }] }
  fireEvent.click(confirm())
  await screen.findByText('新的原稿标记')
  expect(confirm().disabled).toBe(true)
  expect(updates()).toHaveLength(0)
  fireEvent.click(screen.getByLabelText('已核对原稿上的手机建议'))
  fireEvent.click(confirm())
  await screen.findByText('已提交，前往审核与排期')
  expect(updates()).toHaveLength(1)
  expect(updates()[0][1]?.body).toMatchObject({ mode: 'update', target_revision: 'parent', feedback_version: 'second' })
  expect(JSON.stringify(updates())).not.toContain('新的原稿标记')
})

function setup(body: string, document: JSONContent, line: number) {
  const feedback = { id: 'parent', revision: 'basis', title: '手机原稿', body,
    items: [{ line: 0, reason: '调整语气' }, { line, reason: '核对事实' }] }

  const data = { sources: [], phone_feedback: feedback }
  const rest = vi.fn(async (_path: string) => data)
  const ctx = { rest } as unknown as PluginContext

  const draft = { ...blankDraft('edit'), document, revision: 3, title: feedback.title,
    origin: { kind: 'original', content_id: 'parent', content_revision: 'basis' } }

  const controller = writer(ctx, 'test', { draft, dirty: false })
  const editor = new Editor({ extensions: [StarterKit, TableKit], content: document })
  const detach = controller.navigation.bind(editor)

  const view = render(<>
    <input aria-label="稿件标题" defaultValue={draft.title} ref={controller.navigation.title} />
    <WritingSources controller={controller} ctx={ctx} preview={null} />
  </>)

  const selected = () => {
    const { from, to } = editor.state.selection

    return editor.state.doc.textBetween(from, to)
  }

  return {
    controller, rest, feedback, editor, selected, view,
    close() { detach(); editor.destroy(); controller.dispose() }
  }
}

it('selects the exact reviewed occurrence after a hard break without editing or saving', async () => {
  const doc = { type: 'doc', content: [{ type: 'paragraph', content: [
    { type: 'text', text: '咖啡📚' }, { type: 'hardBreak' },
    { type: 'text', text: '咖' }, { type: 'text', text: '啡📚', marks: [{ type: 'bold' }] }
  ] }] }

  const test = setup('咖啡📚\n咖啡📚', doc, 2)

  try {
    fireEvent.click(await screen.findByRole('button', { name: '定位标题' }))
    const input = screen.getByLabelText('稿件标题') as HTMLInputElement
    expect(input.selectionEnd).toBe(input.value.length)
    fireEvent.click(screen.getByRole('button', { name: '定位正文第 2 行' }))
    expect(test.selected()).toBe('咖啡📚')
    expect(test.editor.state.selection.from).toBe(1 + '咖啡📚\n'.length)
    expect(test.controller.state.get().dirty).toBe(false)
    expect(test.rest.mock.calls.every(([path]) => path.startsWith('/content/editor-options'))).toBe(true)
  } finally { test.close() }
})

it('relocates a unique line after local inserts and refuses a changed or ambiguous match', async () => {
  const test = setup('甲\n\n乙', { type: 'doc', content: [paragraph('前言'), paragraph('甲'), paragraph('乙')] }, 3)

  try {
    const locate = await screen.findByRole('button', { name: '定位正文第 3 行' })
    fireEvent.click(locate)
    expect(test.selected()).toBe('乙')
    test.editor.commands.setContent({ type: 'doc', content: [paragraph('乙'), paragraph('甲'), paragraph('乙')] })
    fireEvent.click(locate)
    expect(screen.getByText(/无法唯一定位/)).toBeTruthy()
    test.editor.commands.setContent({ type: 'doc', content: [paragraph('甲'), paragraph('丙')] })
    fireEvent.click(locate)
    expect(screen.getByText(/无法唯一定位/)).toBeTruthy()
    expect(test.editor.state.selection.empty).toBe(true)
  } finally { test.close() }
})

it('maps generated list prefixes, block gaps and table cells to editable content', async () => {
  const doc = { type: 'doc', content: [
    { type: 'heading', attrs: { level: 2 }, content: [{ type: 'text', text: '开篇' }] },
    { type: 'orderedList', attrs: { start: 4 }, content: [
      { type: 'listItem', content: [paragraph('路线'), paragraph('时间')] }
    ] },
    { type: 'table', content: [{ type: 'tableRow', content: ['城市', '地点'].map(text =>
      ({ type: 'tableCell', content: [paragraph(text)] })) }] }
  ] }

  const body = '开篇\n\n4. 路线\n   时间\n\n城市 | 地点'
  const test = setup(body, doc, 4)

  try {
    fireEvent.click(await screen.findByRole('button', { name: '定位正文第 4 行' }))
    expect(test.selected()).toBe('时间')
    test.feedback.items[1].line = 6
    fireEvent.click(screen.getByRole('button', { name: '刷新手机建议' }))
    fireEvent.click(await screen.findByRole('button', { name: '定位正文第 6 行' }))
    expect(test.editor.state.selection.$from.parent.textContent).toBe('城市')
    test.feedback.revision = 'stale'
    fireEvent.click(screen.getByRole('button', { name: '刷新手机建议' }))
    await waitFor(() => expect(screen.queryByRole('button', { name: '定位正文第 6 行' })).toBeNull())
    expect(test.rest).toHaveBeenCalledTimes(3)
    expect(test.controller.state.get().dirty).toBe(false)
  } finally { test.close() }
})

it.each([false, true])('locates marked text without dirtying the writing route (trailing image %s)', async withImage => {
  const revision = 'd'.repeat(64)
  const image = { type: 'image', attrs: { assetId: 'cover', alt: '' } }

  const original = {
    title: '路线安排', document: { type: 'doc', content: [
      paragraph('前言'), paragraph('下午三点集合'), ...(withImage ? [image] : [])
    ] },
    origin: { kind: 'original', content_id: 'post', content_revision: revision }
  }

  const response = { sources: [], phone_feedback: {
    id: 'post', revision, title: original.title, body: '前言\n\n下午三点集合',
    items: [{ line: 0, reason: '精简文字' }, { line: 3, reason: '核对事实' }]
  } }

  let marked = false

  const rest = vi.fn(async (path: string) => {
    if (path.startsWith('/content/editor-options?')) {return marked ? response : { sources: [] }}

    if (path === '/content/writing-drafts/from-content/post') {return original}

    return { item: null }
  })

  $workspaces.set({ [ownerKey(host.state.requestOwner.get())]: { selected: { business_id: 'shop', topic_id: 'travel' } } })

  const { container } = render(<MemoryRouter initialEntries={['/create?new=marked-draft&from_content=post']}>
    <WritingPage ctx={{ rest } as unknown as PluginContext} />
  </MemoryRouter>)

  fireEvent.click(await screen.findByText('原创与来源'))
  expect(screen.queryByRole('button', { name: '定位标题' })).toBeNull()
  marked = true
  fireEvent.click(screen.getByRole('button', { name: '刷新来源与手机建议' }))
  const heading = await screen.findByRole('button', { name: '定位标题' })
  const input = screen.getByLabelText('稿件标题') as HTMLInputElement

  const editor = await screen.findByLabelText('正文编辑器')
  const before = editor.childElementCount
  fireEvent.click(heading)
  expect(container.ownerDocument.activeElement).toBe(input)
  expect(input.selectionStart).toBe(0)
  expect(input.selectionEnd).toBe(original.title.length)
  fireEvent.click(screen.getByRole('button', { name: '定位正文第 3 行' }))
  expect(container.ownerDocument.getSelection()?.toString()).toBe('下午三点集合')
  expect(editor.childElementCount).toBe(before)
  expect(screen.getByText(/尚未修改/)).toBeTruthy()
  expect(rest.mock.calls.map(([path]) => path)).not.toContain('/content/writing-drafts')
})
