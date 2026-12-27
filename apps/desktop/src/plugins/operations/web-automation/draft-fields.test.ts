import { afterEach, expect, it, vi } from 'vitest'

import type { Api, Guest } from '../types'

import { inspectDraft } from './draft-fields'
import { fillDraft, uncertain } from './draft-transfer'

const origin = 'https://example.org'
const site = 'manual-' + 'a'.repeat(32)
const editor = '<input name="title" placeholder="标题"><textarea name="body" placeholder="正文"></textarea>'

const labelled = '<input name="postHeading" placeholder="标题" aria-label="文章标题">' +
  '<textarea name="storyText" placeholder="正文" aria-label="文章正文"></textarea>'

const linked = '<label for="local-cap">文章标题</label><input id="local-cap" name="postHeading" placeholder="标题">' +
  '<label>文章正文<textarea name="storyText" placeholder="正文"></textarea></label>'

const plain = '<input name="title" placeholder="标题">' +
  '<div role="textbox" aria-multiline="true" aria-label="正文" contenteditable="plaintext-only" style="white-space:pre-wrap"></div>'

function setup(fields = editor, path = '/drafts/new') {
  vi.stubGlobal('location', new URL(origin + path))
  window.document.body.innerHTML =
    '<nav><a href="https://example.org/profile/reader">我的主页</a></nav><main><form>' + fields + '</form></main>'
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{ width: 100, height: 30 }] as unknown as DOMRectList)
  const executeJavaScript = vi.fn(async (script: string) => (0, eval)(script))

  const guest = { getURL: () => location.href, executeJavaScript, isConnected: true } as unknown as Guest

  return { inspect: () => inspectDraft(guest, origin, site), executeJavaScript, guest }
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  window.document.body.replaceChildren()
})

it.each([labelled, labelled.replaceAll(/name="[^"]+" /g, ''), linked, linked.replaceAll(/name="[^"]+" /g, '')])(
  'admits a pair of unambiguous labels without exposing site field identifiers %#',
  async markup => {
    const { guest, inspect, executeJavaScript } = setup(markup)
    const sample = await inspect()
    expect(sample.rule).toMatchObject({ title: 'semantic', body: 'semantic' })
    expect(sample.rule.field_digest).toMatch(/^[a-f0-9]{64}$/)
    expect(JSON.stringify(await executeJavaScript.mock.results[0].value)).not.toMatch(/postHeading|storyText|local-cap|文章标题|文章正文/)
    expect((await inspect()).rule).toEqual(sample.rule)
    vi.spyOn(document, 'hasFocus').mockReturnValue(true)
    const api = vi.fn(async () => ({ attempt: 'b'.repeat(32), expires: Date.now() / 1000 + 5, transfer: 'filled' }))
    const preview = { origin, account: 'reader', title: '茶', body: '单次填写', option: 'a', ticket: 'b' }
    await fillDraft({ api: api as unknown as Api, guest, site, origin, check: vi.fn(), sample, payload: {} }, preview)
    expect(document.querySelector('textarea')?.value).toBe(preview.body)
    expect(api).toHaveBeenCalledTimes(2)
  }
)

it.each([
  linked.replace('文章标题', '文章正文'),
  linked.replace('文章正文', '评论'),
  linked.replace('<label ', '<label hidden '),
  linked.replace('<label>', '<label aria-hidden="true">'),
  linked.replace('<label>', '<label aria-label="标题">'),
  linked.replace('文章标题', '<span>文章标题</span>'),
  linked.replace('文章标题', '支付口令'),
  linked.replace('<textarea', '<textarea aria-label="标题"'),
  linked.replace('<label>', '<label for="other">'),
  linked.replace('<label ', '<label for="local-cap">标题</label><label '),
  linked + '<div id="local-cap"></div>',
  linked.replace('for="local-cap"', 'for="another"'),
  linked.replace('placeholder="正文"', 'placeholder="标题"'),
  linked.replace('></textarea>', '>原有草稿</textarea>'),
  '<label for="standard">私聊</label>' + editor.replace('<input ', '<input id="standard" '),
  '<label>正文' + editor.replace('><textarea', '></label><textarea'),
  labelled.replace('aria-label="文章正文"', ''),
  labelled.replace('文章标题', '正文'),
  labelled.replace('storyText', 'replyText'),
  labelled.replace('storyText', 'postHeading'),
  labelled.replace('storyText', 'account_token'),
  labelled.replace('storyText', 'dmText'),
  labelled.replace('storyText', 'storyText" title="评论内容'),
  labelled.replace('storyText', 'comment'),
  labelled.replace('postHeading', 'body'),
  labelled.replace('文章正文', '付款密码'),
  labelled.replace('textarea ', 'textarea aria-describedby="note" '),
  labelled.replace('<input', '<label>聊天<input').replace('<textarea', '</label><textarea'),
  labelled.replace('postHeading', 'title').replace('文章标题', '评论')
])('requires consistent, non-sensitive evidence for labelled fields %#', async markup => {
  await expect(setup(markup).inspect()).rejects.toThrow()
})

it('checks the associated label again before sending text and keeps the old preview unusable', async () => {
  const { guest, inspect, executeJavaScript } = setup(linked)
  const sample = await inspect()
  vi.spyOn(document, 'hasFocus').mockReturnValue(true)

  const api = vi.fn(async () => {
    document.querySelector('label')!.textContent = '标题'

    return { attempt: 'b'.repeat(32), expires: Date.now() / 1000 + 5 }
  })

  const preview = { origin, account: 'reader', title: '茶', body: '不发送', option: 'a', ticket: 'b' }
  const context = { api: api as unknown as Api, guest, site, origin, check: vi.fn(), sample, payload: {} }
  await expect(fillDraft(context, preview)).rejects.toThrow(uncertain)
  expect((await inspect()).rule.field_digest).not.toBe(sample.rule.field_digest)
  expect(executeJavaScript.mock.calls.some(([code]) => code.includes(preview.body))).toBe(false)
  expect(api).toHaveBeenCalledTimes(1)
})

it('blocks a renamed field between the approval and the final guest scan', async () => {
  const { guest, inspect } = setup(labelled)
  const sample = await inspect()
  const execute = guest.executeJavaScript
  vi.spyOn(document, 'hasFocus').mockReturnValue(true)

  guest.executeJavaScript = async (code: string) => {
    if (code.includes('不应填入')) {document.querySelector('textarea')!.name = 'articleText'}

    return execute(code)
  }

  const api = vi.fn(async () => ({ attempt: 'a'.repeat(32), expires: Date.now() / 1000 + 5 }))
  const preview = { origin, account: 'reader', title: '茶', body: '不应填入', option: 'a', ticket: 'b' }
  const context = { api: api as unknown as Api, guest, site, origin, check: vi.fn(), sample, payload: {} }
  await expect(fillDraft(context, preview)).rejects.toThrow(uncertain)
  expect((await inspect()).rule.field_digest).not.toBe(sample.rule.field_digest)
  expect(api).toHaveBeenCalledTimes(1)
  expect(document.querySelector('input')?.value).toBe('')
})

it.each(['expiry', 'logout', 'nonempty', 'lost-receipt'])(
  'never retries a consumed draft transfer after %s',
  async failure => {
    const { inspect, guest, executeJavaScript } = setup()
    const sample = await inspect()
    vi.spyOn(window.document, 'hasFocus').mockReturnValue(true)
    const title = window.document.querySelector('input')!
    const body = window.document.querySelector('textarea')!
    const calls: string[] = []

    const api = (async (_: string, request: { action: string }) => {
      calls.push(request.action)

      if (request.action === 'record') {
        throw Error('private guest script')
      }

      if (failure === 'logout') {
        window.document.querySelector('nav')!.replaceChildren()
      }

      if (failure === 'nonempty') {
        body.value = 'existing'
      }

      return { attempt: 'a'.repeat(32), expires: Date.now() / 1000 + (failure === 'expiry' ? -1 : 5) }
    }) as Api

    const preview = { origin, account: 'reader', title: '标题示例', body: '正文示例', option: 'sample', ticket: 'test' }
    const context = { api, guest, site, origin, check: vi.fn(), sample, payload: {} }
    await expect(fillDraft(context, preview)).rejects.toThrow(uncertain)
    const sent = failure === 'lost-receipt'
    expect(calls).toEqual(sent ? ['fill', 'record'] : ['fill'])
    expect(executeJavaScript.mock.calls.filter(([code]) => code.includes('正文示例'))).toHaveLength(sent ? 1 : 0)
    expect(title.value).toBe(sent ? preview.title : '')
    expect(body.value).toBe(sent ? preview.body : failure === 'nonempty' ? 'existing' : '')
  }
)

it('teaches an empty plain text region without reading it, then transfers literal lines exactly once', async () => {
  const { guest, inspect } = setup(plain)
  const region = window.document.querySelector('form div')!
  const events = vi.fn()

  for (const name of ['input', 'beforeinput', 'change', 'click', 'submit', 'keydown']) {
    window.document.querySelector('form')!.addEventListener(name, events)
  }

  const read = vi.spyOn(region, 'textContent', 'get')
  const sample = await inspect()
  expect(sample.rule.body).toBe('plaintext')
  expect(sample.limits.body).toBe(-1)
  expect(read).not.toHaveBeenCalled()
  expect(region.childNodes).toHaveLength(0)
  const actions: string[] = []

  const api = (async (_: string, request: { action: string }) => {
    actions.push(request.action)

    return request.action === 'fill' ? { attempt: 'b'.repeat(32), expires: Date.now() / 1000 + 5 } : { transfer: 'filled' }
  }) as Api

  const preview = { origin, account: 'reader', title: '茶', body: '第一行🍵\n\n第二行 <b>原文</b>', option: 'a', ticket: 'b' }
  vi.spyOn(window.document, 'hasFocus').mockReturnValue(true)
  await fillDraft({ api, guest, site, origin, check: vi.fn(), sample, payload: {} }, preview)
  expect(actions).toEqual(['fill', 'record'])
  expect(region.childNodes).toHaveLength(1)
  expect(region.firstChild?.nodeType).toBe(Node.TEXT_NODE)
  expect(region.firstChild?.nodeValue).toBe(preview.body)
  expect(window.document.querySelector('input')?.value).toBe('茶')
  expect(events).not.toHaveBeenCalled()
  await expect(inspect()).rejects.toThrow()
})

it.each(['reset', 'replacement', 'account', 'busy', 'limits', 'private', 'focus', 'new route'])(
  'does not confirm a draft when the page changes after the native setters run: %s',
  async drift => {
    const { guest, inspect, executeJavaScript } = setup()
    const sample = await inspect()
    const focus = vi.spyOn(document, 'hasFocus').mockReturnValue(true)
    const body = document.querySelector('textarea')!
    const native = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!

    const write = vi.spyOn(HTMLTextAreaElement.prototype, 'value', 'set').mockImplementation(function (
      this: HTMLTextAreaElement, value: string
    ) {
      native.call(this, value)
      queueMicrotask(() => {
        if (drift === 'reset') {native.call(body, '手动接管的内容')}

        if (drift === 'replacement') {body.replaceWith(body.cloneNode(true))}

        if (drift === 'account') {document.querySelector('nav a')!.setAttribute('href', origin + '/profile/other')}

        if (drift === 'busy') {body.setAttribute('aria-busy', 'true')}

        if (drift === 'limits') {body.maxLength = 300}

        if (drift === 'private') {body.placeholder = '私信'}

        if (drift === 'focus') {focus.mockReturnValue(false)}

        if (drift === 'new route') {vi.stubGlobal('location', new URL(origin + '/posts/new'))}
      })
    })

    const calls: string[] = []

    const api = (async (_: string, request: { action: string }) => {
      calls.push(request.action)

      return request.action === 'fill' ? { attempt: 'a'.repeat(32), expires: Date.now() / 1000 + 5 } : { transfer: 'filled' }
    }) as Api

    const preview = { origin, account: 'reader', title: '茶', body: '正式稿件', option: 'a', ticket: 'b' }
    const context = { api, guest, site, origin, check: vi.fn(), sample, payload: {} }
    await expect(fillDraft(context, preview)).rejects.toThrow(uncertain)
    expect(write).toHaveBeenCalledTimes(1)
    expect(calls).toEqual(['fill'])
    expect(executeJavaScript.mock.calls.filter(([code]) => code.includes('正式稿件'))).toHaveLength(1)
    expect(body.value).toBe(drift === 'reset' ? '手动接管的内容' : '正式稿件')
  }
)

it('does not send a manuscript if the empty field check stalls past its grant', async () => {
  const { inspect, guest, executeJavaScript } = setup(linked)
  const sample = await inspect()
  const preview = { origin, account: 'reader', title: '茶', body: '不可迟发的正文', option: 'a', ticket: 'b' }
  const api = vi.fn(async () => ({ attempt: 'a'.repeat(32), expires: Date.now() / 1000 + 5 }))
  let release!: () => void
  const pause = new Promise<void>(resolve => { release = resolve })
  const initial = await executeJavaScript.mock.results[0].value
  executeJavaScript.mockImplementationOnce(async () => {
    await pause

    return initial
  })
  vi.spyOn(window.document, 'hasFocus').mockReturnValue(true)
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })

  try {
    const context = { api: api as unknown as Api, guest, site, origin, check: vi.fn(), sample, payload: {} }
    const result = vi.fn()
    const pending = fillDraft(context, preview).then(() => result('filled'), error => result(error.message))

    await vi.advanceTimersByTimeAsync(5100)
    expect(result).toHaveBeenCalledWith(uncertain)
    release()
    await pending
    await vi.advanceTimersByTimeAsync(1)
    expect(api).toHaveBeenCalledTimes(1)
    expect(executeJavaScript.mock.calls.some(([code]) => code.includes(preview.body))).toBe(false)
  } finally {
    release()
    vi.useRealTimers()
  }
})

it('times out a suspended guest and ignores its late confirmation without resending', async () => {
  const { inspect, guest } = setup()
  const sample = await inspect()
  const execute = guest.executeJavaScript
  const preview = { origin, account: 'reader', title: '茶', body: '核对超时', option: 'a', ticket: 'b' }
  const actions: string[] = []

  const api = (async (_: string, request: { action: string }) => {
    actions.push(request.action)

    return { attempt: 'a'.repeat(32), expires: Date.now() / 1000 + 5, transfer: 'filled' }
  }) as Api

  let confirm!: (result: boolean) => void
  let entered!: () => void
  const started = new Promise<void>(resolve => { entered = resolve })
  const suspended = new Promise<boolean>(resolve => { confirm = resolve })
  let writes = 0

  guest.executeJavaScript = async (code: string) => {
    if (!code.includes(preview.body)) {return execute(code)}

    writes++
    entered()

    return suspended
  }

  vi.spyOn(document, 'hasFocus').mockReturnValue(true)
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })

  try {
    const pending = fillDraft({ api, guest, site, origin, check: vi.fn(), sample, payload: {} }, preview)
    const rejected = expect(pending).rejects.toThrow(uncertain)
    await Promise.race([started, pending])
    await vi.advanceTimersByTimeAsync(5001)
    await rejected
    confirm(true)
    await vi.advanceTimersByTimeAsync(1)
    expect(writes).toBe(1)
    expect(actions).toEqual(['fill'])
  } finally {
    vi.useRealTimers()
  }
})

it('leaves a replacement rich editor untouched even when its visible text is identical', async () => {
  const { guest, inspect } = setup(plain)
  const sample = await inspect()
  vi.spyOn(document, 'hasFocus').mockReturnValue(true)
  const region = document.querySelector('form div')!

  const observer = new MutationObserver(() => {
    observer.disconnect()
    region.innerHTML = '<p>网页重绘</p>'
  })

  observer.observe(region, { childList: true })
  const api = vi.fn(async () => ({ attempt: 'a'.repeat(32), expires: Date.now() / 1000 + 5, transfer: 'filled' }))
  const preview = { origin, account: 'reader', title: '茶', body: '网页重绘', option: 'a', ticket: 'b' }
  const context = { api: api as unknown as Api, guest, site, origin, check: vi.fn(), sample, payload: {} }
  await expect(fillDraft(context, preview)).rejects.toThrow(uncertain)
  expect(api).toHaveBeenCalledTimes(1)
  expect(region.querySelector('p')?.textContent).toBe('网页重绘')
})

it.each([
  plain.replace('plaintext-only', 'true'),
  plain.replace('aria-multiline="true"', ''),
  plain.replace('aria-label="正文"', 'aria-label="私信"'),
  plain.replace('role="textbox"', 'role="log"'),
  plain.replace('pre-wrap', 'normal'),
  plain.replace('<div ', '<div aria-readonly="true" '),
  plain.replace('<div ', '<div oninput="save()" '),
  plain.replace('<div ', '<div data-placeholder="支付口令" '),
  plain.replace('</div>', '<p></p></div>'),
  plain.replace('</div>', '已有的私有草稿</div>'),
  plain + '<div contenteditable="true"></div>',
  editor + '<div contenteditable="plaintext-only"></div>'
])('stops before teaching ambiguous, private or rich editors %#', async html => {
  await expect(setup(html).inspect()).rejects.toThrow()
})

it.each(['text', 'editor', 'account'])('keeps a newly occupied or replaced editor intact after approval: %s', async drift => {
  const { guest, inspect, executeJavaScript } = setup(plain)
  const sample = await inspect()
  vi.spyOn(window.document, 'hasFocus').mockReturnValue(true)
  const region = window.document.querySelector('form div')!

  const api = vi.fn(async () => {
    if (drift === 'text') { region.textContent = '用户刚写的草稿' }

    if (drift === 'editor') { region.setAttribute('contenteditable', 'true') }

    if (drift === 'account') { window.document.querySelector('nav')!.replaceChildren() }

    return { attempt: 'a'.repeat(32), expires: Date.now() / 1000 + 5 }
  })

  const preview = { origin, account: 'reader', title: '茶', body: '批准的文字', option: 'a', ticket: 'b' }
  const context = {api: api as unknown as Api, guest, site, origin, check: vi.fn(), sample, payload: {}}
  await expect(fillDraft(context, preview)).rejects.toThrow(uncertain)
  expect(api).toHaveBeenCalledTimes(1)
  expect(executeJavaScript.mock.calls.some(([code]) => code.includes('批准的文字'))).toBe(false)
  expect(region.textContent).toBe(drift === 'text' ? '用户刚写的草稿' : '')
  expect(window.document.querySelector('input')?.value).toBe('')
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

it.each([
  ['/studio/story-pad', '写文章', 'article'],
  ['/zh-cn/clubs/compose/', '新建帖子', 'post'],
  ['/contribute', 'New draft', 'draft']
])('infers the editor purpose on a manually demonstrated path %s', async (path, heading, intent) => {
  const { inspect } = setup('<h1>' + heading + '</h1>' + editor, path)
  const sample = await inspect()
  expect(sample.pathname).toBe(path)
  expect(sample.rule).toMatchObject({ path: 'learned', intent, path_digest: expect.stringMatching(/^[a-f0-9]{64}$/) })
  expect(JSON.stringify(sample.rule)).not.toContain(path)
  expect(JSON.stringify(sample.rule)).not.toContain(heading)
  expect((await inspect()).rule).toEqual(sample.rule)
})

it.each([
  '', '<h1 hidden>写文章</h1>', '<h1>编辑旧文章</h1>', '<h1>确认发布</h1>', '<h1>新建私信</h1>',
  '<h1>写文章</h1><h1>新建帖子</h1>', '<h1>写文章<a>修改</a></h1>', '<h1>评论</h1>'
])('requires a unique visible creation heading without collecting arbitrary text %#', async heading => {
  const { inspect } = setup(heading + editor, '/studio/story-pad')
  await expect(inspect()).rejects.toThrow()
})

it.each(['/drafts/new', '/studio/story-pad'])('an explicit private or payment purpose overrides the editor shape on %s', async path => {
  const { inspect } = setup('<h1>撰写私信</h1>' + editor, path)
  await expect(inspect()).rejects.toThrow()
  window.document.querySelector('h1')!.textContent = '写文章'
  window.document.querySelector('form')!.setAttribute('aria-label', '付款申请')
  await expect(inspect()).rejects.toThrow()
})

it.each(['after grant', 'at final scan'])('a change in page purpose %s prevents either field from being filled', async timing => {
  const { guest, inspect } = setup('<h1>写文章</h1>' + editor, '/studio/story-pad')
  const sample = await inspect()
  vi.spyOn(window.document, 'hasFocus').mockReturnValue(true)

  const execute = guest.executeJavaScript

  const changePurpose = () => { window.document.querySelector('h1')!.textContent = '新建帖子' }

  guest.executeJavaScript = async (code: string) => {
    if (timing === 'at final scan' && code.includes('批准的样稿')) { changePurpose() }

    return execute(code)
  }

  const api = vi.fn(async () => {
    if (timing === 'after grant') {changePurpose()}

    return { attempt: 'a'.repeat(32), expires: Date.now() / 1000 + 5 }
  })

  const preview = { origin, account: 'reader', title: '茶', body: '批准的样稿', option: 'a', ticket: 'b' }
  const context = { api: api as unknown as Api, guest, site, origin, check: vi.fn(), sample, payload: {} }
  await expect(fillDraft(context, preview)).rejects.toThrow(uncertain)
  expect(api).toHaveBeenCalledTimes(1)
  expect(window.document.querySelector('input')?.value).toBe('')
  expect(window.document.querySelector('textarea')?.value).toBe('')
})

it.each(['/messages/new', '/drafts/new?token=private', '/drafts/new#private', '/posts/publish', '/checkout',
  '/profile/new', '/member/abcd', '/settings/story', '/comment/create', '/inbox/compose', '/studio/123/edit',
  '/private/start', '/order/submit', '/dm/new', '/compose?to=somebody', '/studio/%2e/compose'])(
  'never inspects an unapproved destination %s',
  async path => {
    const { inspect, executeJavaScript, guest } = setup('<h1>写文章</h1>' + editor, path)
    guest.getURL = () => origin + path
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
