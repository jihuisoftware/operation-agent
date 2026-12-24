import { afterEach, beforeEach, expect, it, onTestFinished, vi } from 'vitest'

import { executeBrowser } from './browser'
import type { Api, BrowserCommand, Guest } from './types'

beforeEach(() => {
  vi.useFakeTimers()
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockReturnValue(100)
  vi.spyOn(HTMLImageElement.prototype, 'naturalWidth', 'get').mockReturnValue(100)
  Object.defineProperty(HTMLElement.prototype, 'innerText', { configurable: true, get() { return this.textContent || '' } })
  vi.stubGlobal('DataTransfer', class {
    files: File[] = []
    items = { add: (file: File) => this.files.push(file) }
  })
})
afterEach(() => { document.body.innerHTML = ''; vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers() })

function fixture(mode: 'success' | 'custom' | 'disabled' | 'pause' | 'disconnect', guided = false, profileText = '暂无笔记') {
  let url = 'about:blank'
  let paused = false
  let submissions = 0
  const events = new EventTarget()

  const guest = {
    addEventListener: events.addEventListener.bind(events),
    removeEventListener: events.removeEventListener.bind(events),
    getURL: () => url,
    capturePage: async () => ({ resize: () => ({ toDataURL: () => 'data:image/png;base64,c2NyZWVu' }) }),
    loadURL: vi.fn(async (next: string) => {
      url = next
      vi.stubGlobal('location', new URL(next))

      if (next.endsWith('/explore/note')) {
        document.body.innerHTML = '<div class="author"><a href="https://www.xiaohongshu.com/user/profile/me">作者</a></div><div id="detail-title">测试图文</div><div id="detail-desc">来自可追溯资料的摘要</div><div class="swiper-slide"><img src="https://sns.xhscdn.com/cover.png"></div>'
      } else if (next.includes('/user/profile/me')) {
        document.body.textContent = profileText
      } else if (next.includes('/note-manager')) {
        document.body.innerHTML = '<article class="note-card" data-note-id="note">已发布</article>'
      } else if (next.includes('/explore')) {
        document.body.innerHTML = '<nav><a href="https://www.xiaohongshu.com/user/profile/me">我</a><button class="publish-btn">＋</button></nav>'
      } else {
        document.body.innerHTML = '<button>上传图文</button><input type="file" accept="image/png"><input placeholder="标题"><textarea placeholder="正文"></textarea><button id="submit">发布</button><div class="image-list img-preview-area"></div>'
        const upload = document.querySelector<HTMLInputElement>('input[type=file]')!
        Object.defineProperty(upload, 'files', { writable: true, value: [] })
        upload.addEventListener('change', () => {
          setTimeout(() => {
            document.querySelector('.image-list')!.innerHTML = '<div class="img-container"><img src="cover.png"><div class="uploading"></div></div>'
            setTimeout(() => document.querySelector('.uploading')?.remove(), 4000)

            if (mode === 'pause') { paused = true }
          }, 4500)
        })
        let submit = document.querySelector('#submit')!
        const custom = mode === 'custom' || mode === 'disabled'

        if (custom) {
          const host = document.createElement('xhs-publish-btn')
          host.attachShadow({ mode: 'closed' }).innerHTML = '<button>发布</button>'

          for (const [name, value] of Object.entries({ 'is-publish': 'true', 'submit-text': '发布', 'submit-disabled': String(mode === 'disabled'), 'submit-loading': 'false' })) {
            host.setAttribute(name, value)
          }

          submit.replaceWith(host)
          submit = host
          document.body.insertAdjacentHTML('beforeend', '<div class="image-preview"><div class="scroll-container"><div class="title"></div></div></div>')
          document.querySelector('input[placeholder="标题"]')!.addEventListener('input', event => {
            const title = (event.target as HTMLInputElement).value
            setTimeout(() => { document.querySelector('.image-preview .title')!.textContent = title }, 300)
          })
        }

        submit.addEventListener(custom ? 'publish' : 'click', () => {
          expect(document.querySelector('.uploading')).toBeNull()

          if (custom) { expect(document.querySelector('.image-preview .title')?.textContent).toBe('测试图文') }
          submissions += 1
          setTimeout(() => {
            document.body.innerHTML = '<p>发布成功</p><a href="https://www.xiaohongshu.com/explore/note">查看笔记</a>'
          }, 3000)
        })
      }

      events.dispatchEvent(new Event('did-stop-loading'))
    }),
    executeJavaScript: vi.fn(async (code: string) => {
      if (mode === 'disconnect' && submissions) { throw new Error('提交后断线') }

      return (0, eval)(code)
    })
  } as unknown as Guest

  const decisions = ['click', 'upload', 'title', 'body', 'submit']
  const decide = vi.fn(async (turn: number) => ({ action: decisions[turn - 1], x: turn * 100, y: 500 }))

  const api = (async (path: string, body?: { screenshot: string; turn: number }) => {
    if (path === '/worker/publish-decision') { expect(body?.screenshot).toMatch(/^data:image\/png;base64,/);

 return decide(body!.turn) }

    if (path === '/policy') {
      return { version: 1, policy: { account_id: '', topic: '测试', enabled: true, paused, publish_method: guided ? 'computer_use' : 'normal' } }
    }

    return path === '/worker/verify-images' ? { state: 'matched' } : { name: 'cover.png', data: '' }
  }) as Api

  const command: BrowserCommand = { id: 'simulated', kind: 'publish', expires: Date.now() / 1000 + 120, payload: {
    account_id: 'me', policy_version: 1, content: { title: '测试图文', body: '来自可追溯资料的摘要', asset_ids: ['cover'] }
  } }

  return { guest, api, command, decide, submissions: () => submissions }
}

it.each([true, false])('waits for a transient login button before publishing; cookies restored: %s', async restored => {
  const test = fixture('success')
  await test.guest.loadURL('https://www.xiaohongshu.com/explore')
  document.querySelector('nav')!.insertAdjacentHTML('beforeend', '<button id="login">登录</button>')

  if (restored) { setTimeout(() => document.querySelector('#login')?.remove(), 4000) }
  const pending = executeBrowser(test.command, test.guest, test.api)
  await vi.advanceTimersByTimeAsync(3900)
  expect(test.submissions()).toBe(0)
  await vi.runAllTimersAsync()
  expect(await pending).toMatchObject(restored ? { state: 'submitted' } : { error_code: 'AUTH_REQUIRED', submitted: false })
  expect(test.submissions()).toBe(restored ? 1 : 0)
})

it.each([true, false])('reloads an empty reused account page once before publication; recovered: %s', async recovered => {
  const test = fixture('success')
  const home = 'https://www.xiaohongshu.com/explore'
  await test.guest.loadURL(home)
  document.body.replaceChildren()
  const load = vi.mocked(test.guest.loadURL)
  const navigate = load.getMockImplementation()!
  load.mockClear()

  if (!recovered) {
    load.mockImplementation(async url => {
      await navigate(url)
      document.body.replaceChildren()
    })
  }

  const pending = executeBrowser(test.command, test.guest, test.api)
  await vi.runAllTimersAsync()
  expect(await pending).toMatchObject(recovered ? { state: 'submitted' } :
    { error_code: 'BROWSER_UNAVAILABLE', error: expect.stringContaining('空白'), submitted: false })
  expect(load.mock.calls.filter(([url]) => url === home)).toHaveLength(1)
  expect(test.submissions()).toBe(recovered ? 1 : 0)
})

it.each(['success', 'custom', 'disabled', 'pause', 'disconnect'] as const)('executes the actual DOM adapter with delayed image and receipt: %s', async mode => {
  const test = fixture(mode)
  const pending = executeBrowser(test.command, test.guest, test.api)
  await vi.runAllTimersAsync()
  const result = await pending
  expect(result.state).toBe({ success: 'submitted', custom: 'submitted', disabled: 'blocked', pause: 'blocked', disconnect: 'unknown' }[mode])
  expect(test.submissions()).toBe(mode === 'pause' || mode === 'disabled' ? 0 : 1)

  if (mode === 'success') { expect(result.url).toBe('https://www.xiaohongshu.com/explore/note') }
})

it.each([
  ['你还没有发布任何内容哦', 1],
  ['你还没有收藏任何内容哦', 0],
] as const)('handles profile evidence before the first publication: %s', async (profileText, submissions) => {
  const test = fixture('success', false, profileText)
  const pending = executeBrowser(test.command, test.guest, test.api)
  await vi.runAllTimersAsync()
  const result = await pending
  expect(result.state).toBe(submissions ? 'submitted' : 'blocked')
  expect(test.submissions()).toBe(submissions)
})

it.each(['me', 'other', 'unknown', 'logged_out', 'verification', 'changed-editor', 'sync-failed', 'changed-during-sync'])(
  'checks the current session before asking for a publication permit when the editor has no identity: %s', async state => {
    const test = fixture('success')
    const partition = 'persist:operations-' + 'a'.repeat(64)
    const parent = document.createElement('div')
    const editor = Object.assign(document.createElement('webview'), test.guest)
    editor.setAttribute('partition', partition)
    document.body.after(parent)
    parent.append(editor)
    onTestFinished(() => parent.remove())
    const home = 'https://www.xiaohongshu.com/explore'
    const append = parent.append.bind(parent)
    const probes: Guest[] = []
    vi.spyOn(parent, 'append').mockImplementation(node => {
      const probe = node as Guest
      append(probe)
      probes.push(probe)
      probe.getURL = () => home

      probe.executeJavaScript = async () => {
        if (state === 'changed-editor') {
          document.body.insertAdjacentHTML('beforeend', '<div role="dialog">安全验证</div>')
        }

        if (['logged_out', 'verification', 'unknown'].includes(state)) {return { state, account_id: '' }}

        return { state: 'logged_in', account_id: state === 'other' ? 'other' : 'me' }
      }

      queueMicrotask(() => probe.dispatchEvent(new Event('dom-ready')))
    })
    const attempt = { id: 'a'.repeat(32), endpoint_id: 'b'.repeat(32), fence: 1, generation: 1 }

    const command = { ...test.command, write_attempt: attempt, intent: 'publish.post',
      payload: { ...test.command.payload, run_epoch: 1 } }

    let observed = ''
    let permits = 0

    const api: Api = async (path, body, method) => {
      if (path === '/platforms/observe') {
        const login = body as { state: string; account_id: string }
        observed = login.state === 'logged_in' ? login.account_id : ''

        if (state === 'changed-during-sync') {
          document.body.insertAdjacentHTML('beforeend', '<nav><a href="https://www.xiaohongshu.com/user/profile/other">我</a></nav>')
        }

        return { ok: state !== 'sync-failed' } as never
      }

      if (path !== '/worker/submit-permit') {return test.api(path, body, method)}
      permits++

      if (observed !== 'me') {throw new Error('提交前未确认实际登录账号')}

      return { ok: true, permit: { id: 'c'.repeat(32), attempt_id: attempt.id, fence: 1, operation: 'publish.post',
        expires: Date.now() / 1000 + 5 } } as never
    }

    const pending = executeBrowser(command, editor, api, undefined, undefined, 'worker')
    await vi.runAllTimersAsync()
    expect(await pending).toMatchObject(state === 'me' ? { state: 'submitted' } : { state: 'blocked', submitted: false })
    expect(permits).toBe(state === 'me' ? 1 : 0)
    expect(test.submissions()).toBe(permits)
    expect(probes).toHaveLength(1)
    expect(probes[0].getAttribute('partition')).toBe(partition)
    expect(probes[0].getAttribute('src')).toBe(home)
    expect(probes[0].isConnected).toBe(false)
  })

it.each([
  ['before', false], ['after', false], ['removed', false], ['before', true], ['after', true],
  ['removed', true], ['stable', false], ['stable', true]
] as const)('rechecks the publish control at the permit boundary %s, visual=%s', async (phase, visual) => {
  const test = fixture('success', visual)
  const selectors = ['button', 'input[type=file]', 'input[placeholder="标题"]', 'textarea', '#submit']
  const previous = Object.getOwnPropertyDescriptor(document, 'elementFromPoint')
  const attempt = { id: 'a'.repeat(32), endpoint_id: 'b'.repeat(32), fence: 1, generation: 1 }

  const command = { ...test.command, write_attempt: attempt, intent: 'publish.post',
    payload: { ...test.command.payload, run_epoch: 1 } }

  let permits = 0

  if (visual) {
    Object.defineProperty(document, 'elementFromPoint', { configurable: true, value: (x: number) =>
      document.querySelector(selectors[Math.round(x / innerWidth * 10) - 1] ?? 'body') })
  }

  const api: Api = async (path, body, method) => {
    if (path === '/platforms/observe') {return { ok: true } as never}

    if (phase === 'before') {document.querySelector('#submit')?.setAttribute('aria-label', '存为草稿')}

    if (path !== '/worker/submit-permit') {return test.api(path, body, method)}
    permits++

    if (phase === 'after') {document.querySelector('#submit')!.setAttribute('role', 'button')}

    if (phase === 'removed') {document.querySelector('#submit')!.remove()}

    return { ok: true, permit: { id: 'c'.repeat(32), attempt_id: attempt.id, fence: 1, operation: 'publish.post',
      expires: Date.now() / 1000 + 5 } } as never
  }

  test.guest.addEventListener('did-stop-loading', () => {
    if (test.guest.getURL().startsWith('https://creator.xiaohongshu.com/')) {
      document.body.insertAdjacentHTML('beforeend', '<header><a href="https://www.xiaohongshu.com/user/profile/me">我的主页</a></header>')
    }
  })

  try {
    const pending = executeBrowser(command, test.guest, api, undefined, undefined, 'worker')
    await vi.runAllTimersAsync()
    const result = await pending

    if (phase === 'stable') {expect(result.state).toBe('submitted')}
    else {
      expect(result).toMatchObject({ state: phase === 'before' ? 'blocked' : 'unknown',
        submitted: phase !== 'before', error_code: 'PUBLISH_LAYOUT_CHANGED' })
    }

    expect(test.submissions()).toBe(phase === 'stable' ? 1 : 0)
    expect(permits).toBe(phase === 'before' ? 0 : 1)
  } finally {
    if (previous) { Object.defineProperty(document, 'elementFromPoint', previous) }
    else { Reflect.deleteProperty(document, 'elementFromPoint') }
  }
})

it.each([false, true])('acts on screenshot coordinates and rejects premature submission: %s', async stop => {
  const test = fixture('success', true)

  const selectors = ['button', 'input[type=file]', 'input[placeholder="标题"]', 'textarea', '#submit']
  const previous = Object.getOwnPropertyDescriptor(document, 'elementFromPoint')
  Object.defineProperty(document, 'elementFromPoint', {configurable:true, value:(x:number) => {
    const index = Math.round(x / innerWidth * 10) - 1

    return document.querySelector(selectors[index] ?? 'body')
  }})

  if (stop) { test.decide.mockResolvedValueOnce({ action: 'submit', x: 500, y: 500 }) }
  const pending = executeBrowser(test.command, test.guest, test.api, undefined, undefined, 'worker')
  await vi.runAllTimersAsync()
  const result = await pending
  expect(test.decide.mock.calls[0]).toEqual([1])
  expect(result.state).toBe(stop ? 'blocked' : 'submitted')
  expect(test.submissions()).toBe(stop ? 0 : 1)

  if (!stop) { expect(test.decide).toHaveBeenCalledTimes(5) }

  if (previous) { Object.defineProperty(document, 'elementFromPoint', previous) } else { Reflect.deleteProperty(document, 'elementFromPoint') }
})

it.each(['confirmed', 'unknown', 'before', 'after', 'late', 'missing', 'fade', 'hidden', 'replaced', 'detail', 'edited', 'closed', 'covered'] as const)('checks comment controls on both sides of permission %s', async mode => {
  let url = 'about:blank'
  let sent = 0
  let permits = 0
  const steps: string[] = []
  const events = new EventTarget()
  const previous = Object.getOwnPropertyDescriptor(document, 'elementFromPoint')
  onTestFinished(() => {
    if (previous) { Object.defineProperty(document, 'elementFromPoint', previous) } else { Reflect.deleteProperty(document, 'elementFromPoint') }
  })
  const mouse: string[] = []

  const guest = {
    addEventListener: events.addEventListener.bind(events), removeEventListener: events.removeEventListener.bind(events),
    getURL: () => url,
    getZoomFactor: () => 1.25,
    sendInputEvent: async ({ type, x, y }: { type: string; x: number; y: number }) => {
      mouse.push(type)
      document.elementFromPoint(x / 1.25, y / 1.25)?.dispatchEvent(new MouseEvent(type.toLowerCase(), { bubbles: true }))
    },
    loadURL: vi.fn(async (next: string) => {
      url = next
      vi.stubGlobal('location', new URL(next))
      document.body.innerHTML = '<nav><a href="https://www.xiaohongshu.com/user/profile/me">我</a></nav>'

      if (next.includes('/search_result')) {
        document.body.innerHTML += '<section class="note-item"><a href="https://www.xiaohongshu.com/explore/other">其他笔记</a></section>'
        const card = document.createElement('section')
        card.className = 'note-item'
        card.innerHTML = '<a href="https://www.xiaohongshu.com/explore/target?xsec_token=kept">目标笔记</a>'

        if (mode === 'late') { setTimeout(() => document.body.append(card), 1500) }
        else if (mode !== 'missing') { document.body.append(card) }

        card.querySelector('a')!.addEventListener('click', event => {
          event.preventDefault()
          url = 'https://www.xiaohongshu.com/explore/target?xsec_token=kept'
          vi.stubGlobal('location', new URL(url))
          document.body.innerHTML = '<nav><a href="https://www.xiaohongshu.com/user/profile/me">我</a></nav><div class="note-detail"><div id="detail-desc">目标笔记</div><div class="interaction-container"><div class="comments-container"></div></div></div>'
          document.querySelector('.note-detail')!.insertAdjacentHTML('afterbegin', '<h1 id="detail-title">标题</h1><div class="swiper-slide"><img src="https://img.xhscdn.com/photo"></div><img src="https://example.org/avatar">')
          document.querySelector('.comments-container')!.innerHTML = '<div class="comment-item" data-comment-id="old"><a href="/user/profile/other">其他用户</a><div class="content">已有评论</div></div>'
          setTimeout(() => {
            const area = document.createElement('div')
            area.className = 'undertake-comment'
            document.querySelector('.interaction-container')!.append(area)
            const controls = '<div class="submit" aria-disabled="true">发送</div><button class="cancel">取消</button>'

            if (mode === 'detail' || mode === 'closed' || mode === 'covered') {
              area.innerHTML = '<p contenteditable="true"></p><span class="inner-when-not-active">说点什么...</span>' + controls
              const entry = area.querySelector('span')!
              entry.getBoundingClientRect = () => new DOMRect(20, 100, 200, 40)
              Object.defineProperty(document, 'elementFromPoint', { configurable: true, value: (x: number, y: number) =>
                mode === 'covered' && mouse.length ? area.querySelector('.submit') : x === 120 && y === 120 ? entry : null })
              area.addEventListener('input', event => {
                const editor = event.target as HTMLElement
                steps.push(`input:${editor.textContent}:${editor.childElementCount}`)
                area.querySelector('.submit')?.removeAttribute('aria-disabled')
              })
              area.addEventListener('mousedown', event => {
                if (event.target === area.querySelector('.submit')) { return }
                steps.push('open')

                if (mode === 'closed') { return }
                setTimeout(() => {
                  area.innerHTML = '<p contenteditable="true"></p>' + controls
                  const cancel = area.querySelector<HTMLElement>('.cancel')!
                  cancel.style.opacity = '0'
                  setTimeout(() => { cancel.style.opacity = '1'; steps.push('expanded') }, 750)
                  area.querySelector('.submit')!.addEventListener('click', () => {
                    sent++
                    document.querySelector('.comments-container')!.insertAdjacentHTML('beforeend', '<div class="comment-item" data-comment-id="new"><a href="/user/profile/me">我</a><div class="content">有依据的回复</div></div>')
                  })
                }, 250)
              })

              return
            }

            area.innerHTML = '<textarea class="comment-input"></textarea>' + controls
            const submit = document.querySelector<HTMLElement>('.submit')!

            if (mode === 'before') {submit.setAttribute('aria-label', '私信')}

            document.querySelector('textarea')!.addEventListener('input', () => {
              if (mode === 'fade' || mode === 'hidden' || mode === 'replaced') { submit.style.opacity = '0' }

              if (mode === 'fade' || mode === 'replaced') {
                setTimeout(() => {
                  submit.style.opacity = '1'

                  if (mode === 'replaced') { submit.setAttribute('role', 'button') }
                }, 250)
              }

              setTimeout(() => submit.removeAttribute('aria-disabled'), 500)
            })
            submit.addEventListener('click', () => {
              sent += 1

              if (mode === 'confirmed' || mode === 'late' || mode === 'fade') {
                document.querySelector('.comments-container')!.insertAdjacentHTML('beforeend', '<div class="comment-item" data-comment-id="new"><a href="https://www.xiaohongshu.com/user/profile/me">我</a><div class="content">有依据的回复</div></div>')
              }
            })
          }, 500)
        })
      }

      events.dispatchEvent(new Event('did-stop-loading'))
    }),
    executeJavaScript: vi.fn(async (code: string) => (0, eval)(code))
  } as unknown as Guest

  const attempt = { id: 'a'.repeat(32), endpoint_id: 'b'.repeat(32), fence: 1, generation: 1 }

  const api = (async (path: string) => {
    if (path === '/worker/submit-permit') {
      permits++

      if (mode === 'after') {document.querySelector('.submit')!.setAttribute('role', 'button')}

      return { ok: true, permit: { id: 'c'.repeat(32), attempt_id: attempt.id, fence: 1, operation: 'comment.create',
        comment_bound: true, expires: Date.now() / 1000 + 5 } }
    }

    return { version: 1, policy: { enabled: true, paused: false, account_id: 'me', topic: '测试' } }
  }) as Api

  const payload = { kind: 'comment', run_epoch: 1, policy_version: 1, account_id: 'me', target: 'note:target',
    inventory_url: 'https://www.xiaohongshu.com/search_result?keyword=test' }

  let context

  if (['detail', 'edited', 'closed', 'covered'].includes(mode)) {
    const reading = executeBrowser({ id: 'read', kind: 'inbox', expires: Date.now() / 1000 + 120,
      payload: { ...payload, read_comment: true } }, guest, api, undefined, undefined, 'web')

    await vi.runAllTimersAsync()
    const read = await reading
    expect(read).toMatchObject({ target: payload.target, account_id: 'me', title: '标题', body: '目标笔记',
      comments: ['已有评论'], images: ['https://img.xhscdn.com/photo'] })
    expect(permits).toBe(0)
    expect(steps).toEqual([])
    context = { title: read.title, body: read.body, images: read.images }
    vi.mocked(guest.loadURL).mockClear()

    if (mode === 'edited') { document.querySelector('#detail-desc')!.textContent = '正文已变化' }
  }

  const result = executeBrowser({ id: 'comment', kind: 'interact', expires: Date.now() / 1000 + 120,
    write_attempt: attempt, comment_protocol: 1, intent: 'comment.create',
    payload: { ...payload, comment_context: context, text: '有依据的回复',
      item: { url: 'https://www.xiaohongshu.com/explore/target' } } }, guest, api, undefined, undefined, 'web')

  await vi.runAllTimersAsync()

  if (context) { expect(guest.loadURL).not.toHaveBeenCalled() }

  if (mode === 'covered') {
    expect(mouse).toEqual(['mouseMove'])
    expect(steps).toEqual([])
    expect(await result).toMatchObject({ submitted: false, error_code: 'COMMENT_EDITOR_NOT_OPEN' })
    expect(sent).toBe(0)
  } else if (mode === 'closed') {
    expect(steps).toEqual(['open'])
    expect(document.querySelector('[contenteditable]')!.textContent).toBe('')
    expect(await result).toMatchObject({ submitted: false, error_code: 'COMMENT_EDITOR_NOT_OPEN' })
    expect(sent).toBe(0)
  } else if (mode === 'edited') {
    expect(await result).toMatchObject({ submitted: false, error_code: 'COMMENT_CONTEXT_CHANGED' })
    expect(sent).toBe(0)
    expect(document.querySelector('textarea')!.value).toBe('')
  } else if (mode === 'missing') {
    expect(await result).toMatchObject({ submitted: false, error_code: 'PAGE_NOT_READY', error: expect.stringContaining('目标笔记') })
    expect(sent).toBe(0)
  } else if (['before', 'after', 'hidden', 'replaced'].includes(mode)) {
    expect(await result).toMatchObject({ state: mode === 'after' ? 'unknown' : 'blocked',
      submitted: mode === 'after', error_code: 'COMMENT_LAYOUT_CHANGED' })
    expect((await result).error).toContain(mode === 'after' ? '核对这篇笔记' : '已跳过这篇笔记')

    if (mode === 'hidden') { expect((await result).error).toContain('不可见') }

    if (mode === 'before') { expect((await result).error).toContain('标签') }
    expect(sent).toBe(0)
  } else {
    expect(await result).toMatchObject({ state: mode === 'unknown' ? 'unknown' : 'confirmed' })
    expect(sent).toBe(1)
  }

  if (mode === 'detail') { expect(steps).toEqual(['open', 'expanded', 'input:有依据的回复:0']) }

  if (mode === 'detail' || mode === 'closed') { expect(mouse).toEqual(['mouseMove', 'mouseDown', 'mouseUp']) }
  expect(permits).toBe(['before', 'hidden', 'missing', 'replaced', 'edited', 'closed', 'covered'].includes(mode) ? 0 : 1)
  expect(guest.loadURL).not.toHaveBeenCalledWith('https://www.xiaohongshu.com/explore/target')
})

it.each(['normal', 'reload', 'stuck', 'switch', 'logout'] as const)('reads three XHS tabs in one account session: %s', async mode => {
  const test = fixture('success')
  const load = vi.mocked(test.guest.loadURL)
  const navigate = load.getMockImplementation()!
  const saved: string[] = []
  let visits = 0
  load.mockImplementation(async url => {
    await navigate(url)

    if (!url.endsWith('/notification')) { return }
    visits++
    document.body.innerHTML = `
      <nav><a href="/user/profile/me">我</a></nav>
      <div class="reds-tabs-list">
        <div class="reds-tab-item active"><span>评论和 @</span></div>
        <div class="reds-tab-item" id="reaction"><span>赞和收藏</span></div>
        <div class="reds-tab-item" id="follow"><span>新增关注</span></div>
      </div><div class="tabs-content-container">暂无评论</div>`

    for (const tab of document.querySelectorAll<HTMLElement>('.reds-tab-item[id]')) {
      tab.onclick = () => {
        if (tab.id === 'reaction' && (mode === 'stuck' || (mode === 'reload' && visits === 1))) { return }
        document.querySelector('.active')!.classList.remove('active')
        tab.classList.add('active')

        if (mode === 'switch') { document.querySelector('nav a')!.setAttribute('href', '/user/profile/other') }

        if (mode === 'logout') { document.body.insertAdjacentHTML('beforeend', '<div role="dialog">扫码登录</div>') }
        document.querySelector('.tabs-content-container')!.textContent = tab.id === 'reaction' ? '暂无点赞' : '暂无关注'
      }
    }
  })

  const api = (async (path: string, body: { source: string }) => {
    if (path !== '/worker/notification-items') { return test.api(path, body) }
    saved.push(body.source)

    return { count: 0 }
  }) as Api

  const payload = { policy_version: 1, account_id: 'me', kind: 'reply', notification_source: 'reply',
    notification_sources: ['reply', 'reaction', 'follow'] }

  const pending = executeBrowser({ ...test.command, kind: 'inbox', payload }, test.guest, api, undefined, undefined, 'desktop')
  await vi.runAllTimersAsync()
  const receipt = await pending
  expect(visits).toBe(mode === 'reload' || mode === 'stuck' ? 2 : 1)
  expect(load.mock.calls.filter(([url]) => url.endsWith('/explore'))).toHaveLength(1)
  expect(test.submissions()).toBe(0)

  if (mode === 'switch' || mode === 'logout') {
    expect(receipt).toMatchObject({ state: 'blocked', error_code: mode === 'switch' ? 'ACCOUNT_CHANGED' : 'AUTH_REQUIRED' })
    expect(saved).toEqual(['reply'])
  } else {
    expect(saved).toEqual(mode === 'stuck' ? ['reply', 'follow'] : payload.notification_sources)
    expect(receipt.notification_counts).toEqual(Object.fromEntries(saved.map(source => [source, 0])))

    if (mode === 'stuck') { expect(receipt.failures.reaction).toContain('赞和收藏') }
  }
})

it.each(['inbox', 'account'] as const)('recovers a missed notification tab click and waits for the matching list: %s', async kind => {
  const test = fixture('success')
  const load = vi.mocked(test.guest.loadURL)
  const navigate = load.getMockImplementation()!
  let clicks = 0
  load.mockImplementation(async url => {
    await navigate(url)

    if (!url.endsWith('/notification')) { return }
    document.body.innerHTML = `
      <nav class="reds-tabs-list">
        <div class="reds-tab-item active"><span>评论和 @</span></div>
        <div class="reds-tab-item" id="likes"><span>赞和收藏</span></div>
      </nav>
      <div class="tabs-content-container"><div class="container">
        <div class="user-info"><a href="/user/profile/user">用户</a></div>
        <div class="interaction-hint"><span>回复了你的评论</span></div>
      </div></div>`
    const likes = document.querySelector<HTMLElement>('#likes')!

    likes.onclick = () => {
      clicks++

      if (clicks === 1) { return }
      document.querySelector('.active')!.classList.remove('active')
      likes.classList.add('active')
      setTimeout(() => { document.querySelector('.interaction-hint span')!.textContent = '赞了你的笔记' }, 2500)
    }
  })

  const payload = { policy_version: 1, account_id: 'me', kind: 'reaction', notification_source: 'reaction',
    ...(kind === 'account' ? { resume_probe: true, readonly_inventory: 'notifications' } : {}) }

  const pending = executeBrowser({ ...test.command, kind, payload }, test.guest, test.api)
  await vi.runAllTimersAsync()
  const receipt = await pending
  expect(receipt).toMatchObject({ notification_source: 'reaction', items: [{ text: '用户 · 赞了你的笔记' }] })
  expect(clicks).toBe(2)
  expect(test.submissions()).toBe(0)
})

it('stops retrying an unresponsive notification tab without importing the previous tab', async () => {
  const test = fixture('success')
  const load = vi.mocked(test.guest.loadURL)
  const navigate = load.getMockImplementation()!
  const attempts: number[] = []
  load.mockImplementation(async url => {
    await navigate(url)

    if (!url.endsWith('/notification')) { return }
    document.body.innerHTML = `
      <nav class="reds-tabs-list">
        <div class="reds-tab-item active"><span>评论和 @</span></div>
        <div class="reds-tab-item" id="likes"><span>赞和收藏</span></div>
      </nav>
      <div class="tabs-content-container">暂无评论</div>`

    document.querySelector<HTMLElement>('#likes')!.onclick = () => { attempts.push(Date.now()) }
  })
  const payload = { policy_version: 1, account_id: 'me', kind: 'reaction', notification_source: 'reaction' }
  const pending = executeBrowser({ ...test.command, kind: 'inbox', payload }, test.guest, test.api)
  await vi.runAllTimersAsync()
  expect(await pending).toMatchObject({
    state: 'blocked', error_code: 'PAGE_NOT_READY', error: expect.stringContaining('「赞和收藏」页签未能切换'), submitted: false
  })
  expect(attempts).toHaveLength(3)
  expect(attempts[1] - attempts[0]).toBeGreaterThanOrEqual(2000)
  expect(Date.now() - attempts[0]).toBeLessThan(20000)
  expect(test.submissions()).toBe(0)
})

it('reads notifications after an old login pause without resuming publication', async () => {
  const test = fixture('success')
  const load = vi.mocked(test.guest.loadURL)
  const navigate = load.getMockImplementation()!
  load.mockImplementation(async url => {
    await navigate(url)

    if (url.endsWith('/explore')) {
      document.body.innerHTML = '<nav><a href="/user/profile/me">我 小明</a></nav><div role="dialog">帮助：登录后可以查看消息</div>'
    } else if (url.endsWith('/notification')) {
      document.body.innerHTML = '<nav class="reds-tabs-list"><div class="reds-tab-item active"><span>评论和 @</span></div></nav><div class="tabs-content-container">暂无评论</div>'
    }
  })

  const api = (async () => ({
    version: 1, policy: { enabled: true, paused: false, account_id: 'me' },
    execution_block: { error_code: 'AUTH_REQUIRED', error: '历史发布暂停' }
  })) as Api

  const pending = executeBrowser({ ...test.command, kind: 'account', payload: {
    policy_version: 1, account_id: 'me', resume_probe: true, readonly_inventory: 'notifications', notification_source: 'reply'
  } }, test.guest, api)

  await vi.runAllTimersAsync()
  expect(await pending).toMatchObject({ state: 'logged_in', account_id: 'me', notification_source: 'reply', items: [] })
  expect(test.submissions()).toBe(0)
})

it('reads actual search DOM during an account diagnostic without any submit path', async () => {
  const events = new EventTarget()
  let url = 'about:blank'

  const guest = {
    addEventListener: events.addEventListener.bind(events), removeEventListener: events.removeEventListener.bind(events),
    getURL: () => url,
    loadURL: async (next: string) => {
      url = next
      vi.stubGlobal('location', new URL(next))
      document.body.innerHTML = '<nav><a href="https://www.xiaohongshu.com/user/profile/me">我</a></nav>'

      if (next.includes('/search_result')) {
        document.body.innerHTML += '<section class="note-item"><a href="https://www.xiaohongshu.com/explore/readonly-note">候选笔记</a></section>'
      }

      events.dispatchEvent(new Event('dom-ready'))
    },
    executeJavaScript: async (code: string) => (0, eval)(code)
  } as unknown as Guest

  const api = (async () => ({ version: 1, policy: { enabled: true, paused: false, account_id: 'me', topic: '测试' } })) as Api

  const pending = executeBrowser({ id: 'read-only-search', kind: 'account', expires: Date.now() / 1000 + 120,
    payload: { policy_version: 1, resume_probe: true, readonly_inventory: 'comment', keywords: ['测试'] } }, guest, api)

  await vi.runAllTimersAsync()
  expect(await pending).toMatchObject({ state: 'logged_in', probe: 'account_and_search', items: [{ id: 'note:readonly-note' }] })
})

it('separates a slow proxy page load from the script execution budget', async () => {
  const events = new EventTarget()
  let url = 'about:blank'
  let loading = false
  let loaded = Promise.resolve()
  const dispatchedWhileLoading: boolean[] = []

  const guest = {
    addEventListener: events.addEventListener.bind(events), removeEventListener: events.removeEventListener.bind(events),
    getURL: () => url, isLoadingMainFrame: () => loading,
    loadURL: async (next: string) => {
      url = next
      loading = true
      vi.stubGlobal('location', new URL(next))
      document.body.innerHTML = '<nav><a href="https://www.xiaohongshu.com/user/profile/me">我</a></nav>'
      loaded = new Promise<void>(resolve => setTimeout(() => {
        loading = false
        events.dispatchEvent(new Event('did-stop-loading'))
        resolve()
      }, 45000))
      events.dispatchEvent(new Event('dom-ready'))
      await loaded
    },
    executeJavaScript: async (code: string) => {
      dispatchedWhileLoading.push(loading)
      await loaded

      return (0, eval)(code)
    }
  } as unknown as Guest

  const api = (async () => ({ version: 1, policy: { enabled: true, paused: false, account_id: 'me', topic: '测试' } })) as Api

  const result = executeBrowser({ id: 'slow-proxy', kind: 'account', expires: Date.now() / 1000 + 600,
    payload: { policy_version: 1, resume_probe: true } }, guest, api)

  await vi.advanceTimersByTimeAsync(46000)
  expect(await result).toMatchObject({ state: 'logged_in', account_id: 'me' })
  expect(dispatchedWhileLoading).toEqual([false])
})

it.each(['search', 'read', 'changed-account'] as const)('collects only in the bound embedded session: %s', async mode => {
  const home = 'https://www.xiaohongshu.com'
  const path = '/explore/abc123abc123abc123abc123'
  const events = new EventTarget()
  let url = ''

  const guest = {
    getURL: () => url,
    addEventListener: events.addEventListener.bind(events),
    removeEventListener: events.removeEventListener.bind(events),
    loadURL: async (next: string) => {
      url = next
      vi.stubGlobal('location', new URL(url))
      const account = mode === 'changed-account' && next.includes(path) ? 'other' : 'me'
      document.body.innerHTML = `<nav><a href="${home}/user/profile/${account}">我</a></nav>`

      if (next.includes('keyword=')) {
        document.body.insertAdjacentHTML('beforeend', `<section class="note-item"><a href="${path}?xsec_token=example">笔记</a></section>`)
      } else if (next.includes(path)) {
        document.body.insertAdjacentHTML('beforeend', '<h1 id="detail-title">游戏推荐</h1><div id="detail-desc">笔记正文</div>')
      }

      events.dispatchEvent(new Event('did-stop-loading'))
    },
    executeJavaScript: async (code: string) => (0, eval)(code)
  } as Guest

  const api = (async () => ({ version: 1, policy: { enabled: true, account_id: 'me', modules: { research: true } } })) as Api

  const payload = { policy_version: 1, account_id: 'me', readonly_inventory: 'xiaohongshu_collection',
    operation: mode === 'search' ? 'search' : 'read', keyword: '游戏', url: home + path }

  const pending = executeBrowser({ id: 'collection', kind: 'account', expires: Date.now() / 1000 + 120, payload }, guest, api)
  await vi.runAllTimersAsync()
  const result = await pending

  if (mode === 'search') { expect(result.urls).toEqual([home + path + '?xsec_token=example']) }

  if (mode === 'read') { expect(result).toMatchObject({ title: '游戏推荐', text: '笔记正文', account_id: 'me', url: home + path }) }

  if (mode === 'changed-account') { expect(result).toMatchObject({ state: 'blocked', error_code: 'ACCOUNT_CHANGED' }) }
})

it('opens search cards through the signed search_result link instead of the bare explore cover link', async () => {
  const home = 'https://www.xiaohongshu.com'
  const id = 'abc123abc123abc123abc123'
  const events = new EventTarget()
  let url = ''

  const guest = {
    getURL: () => url,
    addEventListener: events.addEventListener.bind(events),
    removeEventListener: events.removeEventListener.bind(events),
    loadURL: async (next: string) => {
      url = next
      vi.stubGlobal('location', new URL(url))
      document.body.innerHTML = '<nav><a href="https://www.xiaohongshu.com/user/profile/me">我</a></nav>'

      if (next.includes('keyword=')) {
        document.body.insertAdjacentHTML('beforeend', `<section class="note-item"><a href="${home}/explore/${id}">封面</a><a href="${home}/search_result/${id}?xsec_token=signed&xsec_source=">笔记</a></section>`)
      }

      events.dispatchEvent(new Event('did-stop-loading'))
    },
    executeJavaScript: async (code: string) => (0, eval)(code)
  } as Guest

  const api = (async () => ({ version: 1, policy: { enabled: true, account_id: 'me', modules: { research: true } } })) as Api
  const payload = { policy_version: 1, account_id: 'me', readonly_inventory: 'xiaohongshu_collection', operation: 'search', keyword: '游戏' }
  const pending = executeBrowser({ id: 'collection-search', kind: 'account', expires: Date.now() / 1000 + 120, payload }, guest, api)
  await vi.runAllTimersAsync()
  const result = await pending

  expect(result.urls).toEqual([`${home}/search_result/${id}?xsec_token=signed&xsec_source=`])
})

it('reports one restricted note and returns to the search page instead of parking on /404', async () => {
  const home = 'https://www.xiaohongshu.com'
  const id = 'abc123abc123abc123abc123'
  const search = `${home}/search_result?keyword=%E6%B8%B8%E6%88%8F`
  const events = new EventTarget()
  let url = ''

  const guest = {
    getURL: () => url,
    addEventListener: events.addEventListener.bind(events),
    removeEventListener: events.removeEventListener.bind(events),
    loadURL: async (next: string) => {
      url = next
      vi.stubGlobal('location', new URL(url))
      document.body.innerHTML = '<nav><a href="https://www.xiaohongshu.com/user/profile/me">我</a></nav>'

      if (next.includes(`/search_result/${id}`)) {
        url = `${home}/404?source=/404/sec_x?redirectPath=${encodeURIComponent(`${home}/explore/${id}`)}&error_code=300031&error_msg=${encodeURIComponent('当前笔记暂时无法浏览')}`
        vi.stubGlobal('location', new URL(url))
        document.body.innerHTML = '<nav><a href="https://www.xiaohongshu.com/user/profile/me">我</a></nav><div class="error-page">当前笔记暂时无法浏览</div>'
      } else if (next.includes('keyword=')) {
        document.body.insertAdjacentHTML('beforeend', `<section class="note-item"><a href="${home}/search_result/${id}?xsec_token=signed">笔记</a></section>`)
      }

      events.dispatchEvent(new Event('did-stop-loading'))
    },
    executeJavaScript: async (code: string) => (0, eval)(code)
  } as Guest

  const api = (async () => ({ version: 1, policy: { enabled: true, account_id: 'me', modules: { research: true } } })) as Api

  const payload = { policy_version: 1, account_id: 'me', readonly_inventory: 'xiaohongshu_collection', operation: 'read',
    url: `${home}/search_result/${id}?xsec_token=signed`, fallback_url: search }

  const pending = executeBrowser({ id: 'collection-read', kind: 'account', expires: Date.now() / 1000 + 120, payload }, guest, api)
  await vi.runAllTimersAsync()
  const result = await pending

  expect(result).toMatchObject({ state: 'unavailable', code: 'NOTE_UNAVAILABLE', account_id: 'me' })
  expect(result.reason).toContain('300031')
  expect(guest.getURL()).toBe(search)
})

it('treats a search page that lands on the platform 404 as a retrieval outage, not a restricted note', async () => {
  const home = 'https://www.xiaohongshu.com'
  const events = new EventTarget()
  let url = ''

  const guest = {
    getURL: () => url,
    addEventListener: events.addEventListener.bind(events),
    removeEventListener: events.removeEventListener.bind(events),
    loadURL: async (next: string) => {
      url = next
      vi.stubGlobal('location', new URL(url))
      document.body.innerHTML = '<nav><a href="https://www.xiaohongshu.com/user/profile/me">我</a></nav>'

      if (next.includes('keyword=')) {
        url = `${home}/404?source=/404/sec_search&error_code=300031`
        vi.stubGlobal('location', new URL(url))
        document.body.innerHTML += '<div class="error-page">当前内容暂时无法浏览</div>'
      }

      events.dispatchEvent(new Event('did-stop-loading'))
    },
    executeJavaScript: async (code: string) => (0, eval)(code)
  } as Guest

  const api = (async () => ({ version: 1, policy: { enabled: true, account_id: 'me', modules: { research: true } } })) as Api
  const payload = { policy_version: 1, account_id: 'me', readonly_inventory: 'xiaohongshu_collection', operation: 'search', keyword: '游戏' }
  const pending = executeBrowser({ id: 'collection-search-404', kind: 'account', expires: Date.now() / 1000 + 120, payload }, guest, api)
  await vi.runAllTimersAsync()
  const result = await pending

  expect(result).toMatchObject({ state: 'blocked', error_code: 'SEARCH_UNAVAILABLE' })
  expect(result.error).toContain('搜索结果页无法访问')
})

it.each(['unsigned', 'delayed', 'loading', 'logout', 'paused'] as const)('handles a pending collection search: %s', async mode => {
  const home = 'https://www.xiaohongshu.com'
  const id = 'abc123abc123abc123abc123'
  const signed = `${home}/search_result/${id}?xsec_token=signed&xsec_source=pc_search`
  const events = new EventTarget()
  let url = ''
  let held = false

  const guest = {
    getURL: () => url,
    addEventListener: events.addEventListener.bind(events),
    removeEventListener: events.removeEventListener.bind(events),
    loadURL: async (next: string) => {
      url = next
      vi.stubGlobal('location', new URL(url))
      document.body.innerHTML = '<nav><a href="https://www.xiaohongshu.com/user/profile/me">我</a></nav>'

      if (mode !== 'loading' && next.includes('keyword=')) {
        document.body.insertAdjacentHTML('beforeend', `<section class="note-item"><a href="${home}/explore/${id}">封面</a></section>`)
      }

      events.dispatchEvent(new Event('did-stop-loading'))
    },
    executeJavaScript: async (code: string) => (0, eval)(code)
  } as Guest

  const api = (async () => ({ version: 1, web_held: held, policy: { enabled: true, account_id: 'me', modules: { research: true } } })) as Api
  const payload = { policy_version: 1, account_id: 'me', readonly_inventory: 'xiaohongshu_collection', operation: 'search', keyword: '游戏' }
  const pending = executeBrowser({ id: 'collection-bare-links', kind: 'account', expires: Date.now() / 1000 + 120, payload }, guest, api)
  await vi.advanceTimersByTimeAsync(1000)
  expect(url).toContain('/search_result?keyword=')

  if (mode === 'delayed') { document.querySelector('.note-item')!.insertAdjacentHTML('beforeend', `<a href="${signed}">笔记</a>`) }

  if (mode === 'logout') { document.body.innerHTML = '<div class="login-container">手机登录 获取验证码</div>' }

  if (mode === 'paused') { held = true }
  await vi.runAllTimersAsync()
  const result = await pending

  if (mode === 'delayed') {
    expect(result.urls).toEqual([signed])
  } else {
    const expected = { unsigned: 'SEARCH_UNAVAILABLE', loading: 'PAGE_NOT_READY', logout: 'AUTH_REQUIRED', paused: 'CONTROL_PAUSED' }
    expect(result).toMatchObject({ state: 'blocked', error_code: expected[mode] })
    expect(result.error.includes('xsec_token')).toBe(mode === 'unsigned')
  }
})

it.each(['success', 'disconnect', 'pause'] as const)(
  '混合模式正常页面先用本地，提交后断线或接管也不改用视觉重发 %s',
  async mode => {
    const test = fixture(mode)

    const api: Api = async <T>(path: string, body?: unknown) => {
      const result = await test.api<T>(path, body)

      if (path === '/policy') {
        const current = result as { policy: Record<string, unknown> }
        current.policy.publish_method = 'hybrid'
        current.policy.web_visual_fallback = true
      }

      return result
    }

    const result = executeBrowser(
      { ...test.command, web_method: 'hybrid' },
      test.guest,
      api,
      undefined,
      undefined,
      'owner'
    )

    await vi.runAllTimersAsync()
    expect((await result).state).toBe(mode === 'success' ? 'submitted' : mode === 'disconnect' ? 'unknown' : 'blocked')
    expect(test.decide).not.toHaveBeenCalled()
    expect(test.submissions()).toBe(mode === 'pause' ? 0 : 1)
  }
)
