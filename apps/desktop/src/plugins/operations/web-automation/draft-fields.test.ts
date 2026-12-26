import { afterEach, expect, it, vi } from 'vitest'

import type { Guest } from '../types'

import { inspectDraft } from './draft-fields'

const origin = 'https://example.org'
const site = 'manual-' + 'a'.repeat(32)
const editor = '<input name="title" placeholder="标题"><textarea name="body" placeholder="正文"></textarea>'

function setup(fields = editor, path = '/drafts/new') {
  vi.stubGlobal('location', new URL(origin + path))
  window.document.body.innerHTML =
    '<nav><a href="https://example.org/profile/reader">我的主页</a></nav><main><form>' + fields + '</form></main>'
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{ width: 100, height: 30 }] as unknown as DOMRectList)
  const executeJavaScript = vi.fn(async (script: string) => (0, eval)(script))

  const guest = { getURL: () => location.href, executeJavaScript, isConnected: true } as unknown as Guest

  return { inspect: () => inspectDraft(guest, origin, site), executeJavaScript }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  window.document.body.replaceChildren()
})

it('distinguishes a zero maxlength from a missing limit and rechecks live changes', async () => {
  const { inspect } = setup()
  const title = window.document.querySelector('input')!
  title.maxLength = 0
  const first = await inspect()
  expect(first.limits).toEqual({ title: 0, body: -1 })
  title.maxLength = 5
  const changed = await inspect()
  expect(changed.limits).toEqual({ title: 5, body: -1 })
  expect(changed.sample).toBe(first.sample)
})

it('recognizes the two blank fields without changing values or firing form events', async () => {
  const { inspect } = setup()
  const input = vi.spyOn(HTMLInputElement.prototype, 'value', 'set')
  const body = vi.spyOn(HTMLTextAreaElement.prototype, 'value', 'set')
  const event = vi.fn()

  for (const type of ['input', 'change', 'submit', 'click']) {
    window.document.querySelector('form')!.addEventListener(type, event)
  }

  const sample = await inspect()
  expect(sample.rule).toEqual({ path: '/drafts/new', title: 'title', body: 'body', order: 'title-first' })
  expect(sample.principal).toMatch(/^[a-f0-9]{64}$/)
  expect(await inspect()).toEqual(sample)
  expect(JSON.stringify(sample)).not.toMatch(/reader|example|<input/)
  expect(input).not.toHaveBeenCalled()
  expect(body).not.toHaveBeenCalled()
  expect(event).not.toHaveBeenCalled()
})

it('distinguishes a different order, field names and exact path', async () => {
  const { inspect } = setup(
    '<textarea name="content" placeholder="Content"></textarea><input name="headline" placeholder="Title">',
    '/posts/new'
  )

  expect((await inspect()).rule).toEqual({
    path: '/posts/new',
    title: 'headline',
    body: 'content',
    order: 'body-first'
  })
})

it.each(['/messages/new', '/drafts/new?token=private', '/drafts/new#private', '/posts/publish', '/checkout'])(
  'never inspects an unapproved destination %s',
  async path => {
    const { inspect, executeJavaScript } = setup(editor, path)
    await expect(inspect()).rejects.toThrow()
    expect(executeJavaScript).not.toHaveBeenCalled()
  }
)

it.each([
  editor + '<input type="hidden">',
  editor + '<input type="password">',
  editor + editor,
  editor.replace('标题', '验证码'),
  editor.replace('<input', '<input hidden'),
  editor + '<iframe></iframe>',
  editor.replace('<input', '<input autocomplete="cc-number"'),
  editor.replace('标题', '密码'),
  editor.replace('<textarea', '<textarea readonly'),
  editor.replace('<input', '<input value="private"'),
  editor.replace('name="body"', 'name="body" aria-label="付款密码"'),
  editor + '<div role="dialog">登录</div>'
])('rejects ambiguity, private pages and non-empty drafts %#', async html => {
  const { inspect } = setup(html)
  await expect(inspect()).rejects.toThrow()
})
