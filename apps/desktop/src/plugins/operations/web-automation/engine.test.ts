import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import type { Api, Guest } from '../types'

import { observe, parse, perform } from './assistant'
import { inspectSurface } from './controls'
import { mouse, selectControl } from './engine'

const url = 'https://example.org/home'
const binding = { version: 1, site: 'manual-abc', worker: 'one' }

const empty = async () => {}

const guard = () => {}

function fixture() {
  let current = url

  const guest = Object.assign(document.createElement('webview'), {
    getURL: () => current,
    getZoomFactor: () => 1.25,
    executeJavaScript: async (code: string) => (0, eval)(code),
    sendInputEvent: vi.fn(async () => {}),
    getWebContentsId: () => 4
  }) as unknown as Guest

  document.body.innerHTML =
    '<nav><a href="https://example.org/activity">赛事活动</a></nav><article><a href="https://example.org/post">活动</a></article>'
  document.body.append(guest)

  return {
    guest,
    replace: () => {
      current = 'https://example.org/next'
    }
  }
}

beforeEach(() => {
  vi.stubGlobal('location', new URL(url))
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(10, 20, 60, 40))
  vi.stubGlobal('crypto', globalThis.crypto)
  Object.defineProperty(document, 'elementFromPoint', {
    configurable: true,
    value: () => document.querySelector('nav a')
  })
})
afterEach(() => {
  document.body.innerHTML = ''
  Reflect.deleteProperty(document, 'elementFromPoint')
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
it('未知站点只暴露同源普通链接，不把登录按钮误判为表单', () => {
  fixture()
  document
    .querySelector('nav')!
    .insertAdjacentHTML(
      'beforeend',
      '<a href="https://example.org/logout">退出</a><a href="https://example.org/a?token=abc">消息</a><a href="https://other.example/a">活动</a><button>登录/注册</button>'
    )
  const view = inspectSurface({ kind: 'links', url })
  expect(view).toMatchObject({ login: 'logged_out', privatePage: false, controls: [{ name: '赛事活动' }] })
  document.body.insertAdjacentHTML('beforeend', '<input type="password">')
  expect(inspectSurface({ kind: 'links', url })).toMatchObject({ privatePage: true, controls: [] })
})
it('当前业务通过验证才能执行，迟到的模型选择不能作用在新页面', async () => {
  const { guest, replace } = fixture()

  const api = vi.fn(async () => {
    replace()

    return { index: 0, ticket: 'x', method: 'model' }
  })

  await expect(
    selectControl(guest, api as Api, binding, empty, { url, kind: 'links' }, 'navigation', '比赛', 'a')
  ).rejects.toThrow('网页已变化')
  expect(guest.sendInputEvent).not.toHaveBeenCalled()
})
it('同义入口优先本地，只有唯一控件可执行，悬停后重查坐标', async () => {
  const { guest } = fixture()

  const api = vi.fn(async (path: string, body: Record<string, unknown>) => {
    expect(path).toBe('/worker/web-resolve')
    expect(body.local).toBe(0)

    return { method: 'dom', index: 0, ticket: 'x' }
  })

  const selected = await selectControl(
    guest,
    api as Api,
    binding,
    empty,
    { url, kind: 'links' },
    'activity',
    '活动',
    'actor'
  )

  expect(selected?.target.name).toBe('赛事活动')

  const check = vi.fn(async () => {
    if (check.mock.calls.length === 2) {
      document.querySelector('nav a')!.setAttribute('href', 'https://example.org/delete')
    }
  })

  await expect(mouse(guest, { url, kind: 'links' }, selected!.target, check)).rejects.toThrow()
  expect(guest.sendInputEvent).toHaveBeenCalledTimes(1)
})
it('网页助手拒绝提交，检查登录与发现入口不调用模型', async () => {
  const { guest } = fixture()
  expect(() => parse('进入活动页面，提交报名', 'manual-abc')).toThrow()
  expect(() => parse('打开登录页，进入活动中心', 'manual-abc')).toThrow('手动完成登录')
  expect(parse('随便进入一个帖子，找到评论按钮，并点击但不发评论。', 'xiaohongshu')?.map(s => s.kind)).toEqual([
    'post',
    'locate',
    'comment'
  ])
  const api = vi.fn()
  const ctx = { guest, binding, api: api as Api, check: empty, guard, origin: 'https://example.org' }
  const view = await observe(ctx)
  expect(await perform(ctx, { kind: 'discover', name: '发现入口' }, view)).toContain('活动')
  expect(api).not.toHaveBeenCalled()
})
it('复用已学的无文字入口前重新核对无障碍名称，拒绝被替换的按钮', async () => {
  const { guest } = fixture()
  document.querySelector('nav a')!.textContent = ''
  const operationsAX = vi.fn(async () => [{ x: 10, y: 20, w: 60, h: 40, name: '赛事活动' }])
  vi.stubGlobal('hermesDesktop', { operationsAX })
  const api = vi.fn(async () => ({ method: 'memory', index: 0, ticket: 'cached' }))

  const pick = () =>
    selectControl(guest, api as Api, binding, empty, { url, kind: 'links' }, 'activity', '活动', 'actor')

  expect(await pick()).toMatchObject({ method: 'memory', name: '赛事活动', target: { name: '' } })
  operationsAX
    .mockResolvedValueOnce([{ x: 10, y: 20, w: 60, h: 40, name: '赛事活动' }])
    .mockResolvedValueOnce([{ x: 10, y: 20, w: 60, h: 40, name: '退出' }])
  await expect(pick()).rejects.toThrow('无障碍名称已变化')
  expect(guest.sendInputEvent).not.toHaveBeenCalled()
})
it('结构模型不能唯一选择后仅按本轮许可发送截图，输入内容出现时丢弃', async () => {
  const { guest } = fixture()
  const capturePage = vi.fn(async () => ({ resize: () => ({ toDataURL: (): string => 'data:image/png;base64,mock' }) }))
  Object.assign(guest, { capturePage })

  const api = vi.fn(async (_path: string, body: { screenshot?: string }) =>
    body.screenshot ? { index: 0, ticket: 'visual', method: 'vision' } : { index: -1, method: 'model' }
  )

  const pick = (visual: boolean) =>
    selectControl(
      guest,
      api as Api,
      binding,
      empty,
      { url, kind: 'links' },
      'navigation',
      '竞赛',
      '',
      undefined,
      [],
      visual
    )

  expect(await pick(false)).toBeNull()
  expect(capturePage).not.toHaveBeenCalled()
  expect(await pick(true)).toMatchObject({ method: 'vision', name: '赛事活动' })
  expect(capturePage).toHaveBeenCalledOnce()
  capturePage.mockImplementationOnce(async () => {
    document.body.insertAdjacentHTML('beforeend', '<input value="已有草稿">')

    return { resize: () => ({ toDataURL: () => 'private' }) }
  })
  await expect(pick(true)).rejects.toThrow('已丢弃')
  expect(api.mock.calls.filter(([, body]) => body.screenshot)).toHaveLength(1)
})

it.each(['login', 'links', 'editor', 'comment', 'inbox', 'tabs'] as const)(
  '混合模式 %s 零候选仍查无障碍树并请求结构分析，不猜测点击',
  async kind => {
    const { guest } = fixture()
    document.querySelector('nav')!.remove()
    const operationsAX = vi.fn(async () => [])
    vi.stubGlobal('hermesDesktop', { operationsAX })
    const api = vi.fn(async () => ({ method: 'model', index: -1 }))
    await expect(
      selectControl(
        guest,
        api as Api,
        binding,
        empty,
        { url, kind },
        kind === 'links' ? 'activity' : kind,
        '查找入口',
        ''
      )
    ).resolves.toBeNull()
    expect(operationsAX).toHaveBeenCalledOnce()
    expect(api).toHaveBeenCalledWith(
      '/worker/web-resolve',
      expect.objectContaining({ local: -1, ask: true, choices: [] })
    )
    expect(guest.sendInputEvent).not.toHaveBeenCalled()
  }
)
it('两个登录入口不按第一个猜测，模型选定后仍在本地核对命中并验证弹窗', async () => {
  const { guest } = fixture()
  document.querySelector('nav')!.innerHTML = '<button>登录</button><button>登录/注册</button>'
  const [one, two] = document.querySelectorAll('button')
  const wrong = vi.fn()
  one.onclick = wrong
  two.onclick = () => document.body.insertAdjacentHTML('beforeend', '<div role="dialog">扫码登录</div>')
  Object.defineProperty(document, 'elementFromPoint', { configurable: true, value: () => two })
  const api = vi.fn(async () => ({ index: 1, method: 'model', ticket: 'demo' }))
  const ctx = { guest, api: api as Api, binding, check: empty, guard, origin: 'https://example.org' }
  const result = await perform(ctx, { kind: 'login', name: '打开登录页' }, await observe(ctx))
  expect(result).toContain('请在网页内手动登录')
  expect(wrong).not.toHaveBeenCalled()
  expect(api).toHaveBeenCalledWith(
    '/worker/web-resolve',
    expect.objectContaining({ task: 'login', local: -1, ask: true })
  )
  expect(api).toHaveBeenCalledWith('/worker/web-observe', expect.objectContaining({ ok: true, ticket: 'demo' }))
})
it('普通模式和输入密码的页面都不能调用模型，隐藏登录表单不阻止公开入口', async () => {
  const { guest } = fixture()
  const api = vi.fn()
  await selectControl(
    guest,
    api as Api,
    { ...binding, local: true },
    empty,
    { url, kind: 'login' },
    'login',
    '打开登录页',
    ''
  )
  document.body.insertAdjacentHTML(
    'beforeend',
    '<form hidden><input type=password></form><div class="login-btn">去登录</div>'
  )
  expect(inspectSurface({ url, kind: 'login' })).toMatchObject({ privatePage: false, controls: [{ name: '去登录' }] })
  document.querySelector('form')!.hidden = false
  await expect(
    selectControl(guest, api as Api, binding, empty, { url, kind: 'login' }, 'login', '打开登录页', '')
  ).rejects.toThrow()
  expect(api).not.toHaveBeenCalled()
})

it.each([true, false])('零候选视觉返回的位置只能打开本地确认的登录入口 (safe=%s)', async safe => {
  const { guest } = fixture()
  document.querySelector('nav')!.remove()
  const item = document.createElement('span')
  item.textContent = safe ? '立即登录' : '授权登录'
  document.body.append(item)
  Object.defineProperty(document, 'elementFromPoint', { configurable: true, value: () => item })
  const onClick = vi.fn(() => document.body.insertAdjacentHTML('beforeend', '<div role="dialog">手机登录</div>'))
  item.onclick = onClick
  const capturePage = vi.fn(async () => ({ resize: () => ({ toDataURL: () => 'mock' }) }))
  Object.assign(guest, { capturePage })

  const api = vi.fn(async (path: string, b: { screenshot?: string; local?: number }) => {
    if (path.endsWith('observe')) {
      return { saved: true }
    }

    if (b.screenshot) {
      return { index: -1, method: 'vision', point: [40, 50] }
    }

    if (b.local === 0) {
      return { index: 0, ticket: 'verified', method: 'dom' }
    }

    return { index: -1, method: 'model' }
  })

  const progress = vi.fn()

  const ctx = {
    guest,
    api: api as Api,
    binding,
    check: empty,
    guard,
    origin: 'https://example.org',
    visual: true,
    progress
  }

  const run = perform(ctx, { kind: 'login', name: '打开登录页' }, await observe(ctx))

  if (safe) {
    expect(await run).toContain('视觉模型')
  } else {
    await expect(run).rejects.toThrow('未核实')
  }

  expect(capturePage).toHaveBeenCalledOnce()
  expect(onClick).toHaveBeenCalledTimes(safe ? 1 : 0)
  expect(progress).toHaveBeenCalledWith(expect.stringContaining('结构模型'))
  expect(progress).toHaveBeenCalledWith(expect.stringContaining('视觉模型'))
})
it('已打开的登录表单不再点击，也不向模型发送任何内容', async () => {
  const { guest } = fixture()
  document.body.insertAdjacentHTML('beforeend', '<form><input type=password></form>')
  const api = vi.fn()
  const ctx = { guest, api: api as Api, binding, check: empty, guard, origin: 'https://example.org', visual: true }
  expect(await perform(ctx, { kind: 'login', name: '打开登录页' }, await observe(ctx))).toContain('已打开')
  expect(api).not.toHaveBeenCalled()
})
it.each(['account', 'fields', 'list', 'discover'] as const)(
  '页面观察 %s 无证据也进入分析，模型不能冒充本地核验',
  async kind => {
    const { guest } = fixture()
    document.querySelector('nav')!.remove()
    document.querySelector('article')!.remove()
    const api = vi.fn(async () => ({ method: 'model', index: -1, next: 'signed' }))
    const ctx = { guest, api: api as Api, binding, check: empty, guard, origin: 'https://example.org' }
    await expect(perform(ctx, { kind, name: kind }, await observe(ctx))).rejects.toThrow('未能从当前网页核实')
    expect(api).toHaveBeenCalledWith('/worker/web-resolve', expect.objectContaining({ task: kind, ask: true }))
  }
)

it('公开页面缺少搜索入口时使用结构兜底，搜索词不作为模型输入', async () => {
  const { guest } = fixture()
  const api = vi.fn(async () => ({ method: 'model', index: -1 }))
  const ctx = { guest, api: api as Api, binding, check: empty, guard, origin: 'https://example.org' }
  await expect(perform(ctx, { kind: 'search', name: '我的测试词' }, await observe(ctx))).rejects.toThrow('搜索表单')
  expect(api).toHaveBeenCalledWith('/worker/web-resolve', expect.objectContaining({ task: 'search', ask: true }))
  expect(JSON.stringify(api.mock.calls)).not.toContain('我的测试词')
})

it('登录入口无障碍名称唯一时跳过模型，使用点击位置复核', async () => {
  const { guest } = fixture()
  document.querySelector('nav')!.remove()
  const node = document.createElement('span')
  node.textContent = '登录'
  document.body.append(node)
  Object.defineProperty(document, 'elementFromPoint', { configurable: true, value: () => node })
  vi.stubGlobal('hermesDesktop', { operationsAX: async () => [{ name: '登录', x: 10, y: 20, w: 60, h: 40 }] })
  const api = vi.fn(async () => ({ method: 'ax', index: 0, ticket: 'ok' }))

  const picked = await selectControl(
    guest,
    api as Api,
    binding,
    empty,
    { url, kind: 'login' },
    'login',
    '打开登录页',
    ''
  )

  expect(picked?.target.name).toBe('登录')
  expect(api).toHaveBeenCalledWith('/worker/web-resolve', expect.objectContaining({ method: 'ax', local: 0 }))
})

it('首帧尚未提交时先重查页面，再重试本地截图，不重复结构模型请求', async () => {
  const { guest } = fixture()

  const capturePage = vi
    .fn(async () => ({ resize: () => ({ toDataURL: () => 'mock' }) }))
    .mockRejectedValueOnce(Error('UnknownVizError'))

  Object.assign(guest, { capturePage })

  const api = vi.fn(async (_path: string, b: { screenshot?: string }) =>
    b.screenshot ? { index: 0, method: 'vision', ticket: 'x' } : { method: 'model', index: -1 }
  )

  const picked = await selectControl(
    guest,
    api as Api,
    binding,
    empty,
    { url, kind: 'links' },
    'navigation',
    '比赛',
    '',
    undefined,
    [],
    true
  )

  expect(picked?.method).toBe('vision')
  expect(capturePage).toHaveBeenCalledTimes(2)
  expect(api).toHaveBeenCalledTimes(2)
})

it('模型建议等待时再次查找入口，只有新出现并被核实的通知入口可用', async () => {
  const { guest } = fixture()

  const api = vi.fn(async (_path: string, body: { local: number }) => {
    if (body.local === -1) {
      document.querySelector('nav')!.insertAdjacentHTML('beforeend','<a href="https://example.org/notifications">通知中心</a>')

      return {index:-1,method:'model',next:'wait'}
    }

    return {index:body.local,method:'dom',ticket:'confirmed'}
  })

  const result = await selectControl(guest, api as Api, binding, empty, {url,kind:'inbox'}, 'notifications','通知','actor')
  expect(result?.name).toBe('通知中心')
  expect(api).toHaveBeenCalledTimes(2)
  expect(guest.sendInputEvent).not.toHaveBeenCalled()
})
