import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { BrowserExecution } from '../browser-execution'
import { waitForRead } from '../browser-wait'
import type { Api, BrowserCommand, Guest } from '../types'

import { strategyFor } from './engine'

const url = 'https://www.xiaohongshu.com/explore'

const sleep = async () => {}
const policy = { policy: { enabled: true, publish_method: 'hybrid' }, version: 1 }

function fixture(kind: BrowserCommand['kind'], payload: BrowserCommand['payload'], hybrid = true) {
  const guest = Object.assign(document.createElement('webview'), {
    getURL: () => location.href,
    executeJavaScript: async (code: string) => (0, eval)(code),
    getZoomFactor: () => 1,
    sendInputEvent: vi.fn(async () => {})
  }) as unknown as Guest

  document.body.append(guest)

  const command: BrowserCommand = {
    id: 'test',
    kind,
    payload: { ...payload, policy_version: 1 },
    web_method: hybrid ? 'hybrid' : undefined,
    expires: Date.now() / 1000 + 100
  }

  const execution = new BrowserExecution(command, guest)

  const api = vi.fn(async (path: string, _body?: unknown): Promise<unknown> => {
    if (path === '/policy') {
      return policy
    }

    if (path === '/worker/web-resolve') {
      return { method: 'model', index: 0, ticket: 'proof' }
    }

    return { saved: true }
  })

  execution.strategy = strategyFor(command, execution, api as Api, 'worker')

  return { execution, api, guest }
}

beforeEach(() => {
  vi.stubGlobal('location', new URL(url))
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(20, 25, 60, 30))
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
  Reflect.deleteProperty(document, 'elementFromPoint')
})

it.each<[BrowserCommand['kind'], BrowserCommand['payload']]>([
  ['account', { readonly_inventory: 'xiaohongshu_collection' }],
  ['account', { readonly_inventory: 'xiaohongshu_metrics' }],
  ['publish', {}],
  ['verify', { kind: 'publish' }],
  ['interact', { kind: 'reply' }],
  ['message_review', { source: 'reply', verify_only: true }],
  ['inbox', { kind: 'comment' }],
  ['account', { wake_probe: true }]
])('混合网页任务 %s 通过原读取确认恢复后才学习', async (kind, payload) => {
  const { execution, api, guest } = fixture(kind, payload)
  let reads = 0
  const read = async () => ++reads >= 14
  expect(await waitForRead(read, Boolean, 10000, false, sleep, execution)).toBe(true)
  expect(api).toHaveBeenCalledWith(
    '/worker/web-resolve',
    expect.objectContaining({ task: 'recovery', command_id: 'test' })
  )
  expect(api).toHaveBeenCalledWith('/worker/web-observe', expect.objectContaining({ ok: true, ticket: 'proof' }))
  expect(guest.sendInputEvent).not.toHaveBeenCalled()
  execution.finish()
})

it('普通模式和敏感页面不外发页面，完成提交后不再触发控件定位', async () => {
  for (const hybrid of [false, true]) {
    const { execution, api } = fixture('publish', {}, hybrid)

    if (hybrid) {
      document.body.insertAdjacentHTML('beforeend', '<input type=password>')
    }

    let reads = 0
    await waitForRead(async () => ++reads >= 15, Boolean, 5000, false, sleep, execution)
    expect(api.mock.calls.filter(([p]) => p === '/worker/web-resolve')).toHaveLength(0)
    await execution.submission()
    expect(await execution.strategy?.recover('editor', 'editor', 'me', sleep)).toBeFalsy()
    execution.finish()
  }
})

it('只读恢复不会重发，私信与提交后的页面不外发结构和截图', async () => {
  for (const command of ['interact', 'publish'] as const) {
    const { execution, api, guest } = fixture(
      command,
      command === 'publish' ? {} : { kind: 'dm', operator_dm: 'approved', item: { thread_id: 'thread' } }
    )

    if (command === 'publish') {
      await execution.submission()
    }

    document.body.insertAdjacentHTML('beforeend', '<header><button>更多</button></header><article>不应发送</article>')
    let reads = 0
    await waitForRead(async () => ++reads >= 10, Boolean, 10000, false, sleep, execution)
    const body = api.mock.calls.find(([path]) => path === '/worker/web-resolve')?.[1]
    expect(body).toMatchObject({ summary: {}, choices: [{ name: '等待页面加载' }] })
    expect(JSON.stringify(body)).not.toMatch(/不应发送|screenshot|thread|更多/)
    expect(guest.sendInputEvent).not.toHaveBeenCalled()
    expect(api.mock.calls.every(([path]) => !path.includes('permit'))).toBe(true)
    execution.finish()
  }
})

it('模型分析时被接管或网页地址改变均停止，不重新执行原读取', async () => {
  for (const changed of ['page', 'control']) {
    vi.stubGlobal('location', new URL(url))
    const { execution, api } = fixture('account', {})
    api
      .mockImplementationOnce(async () => policy)
      .mockImplementationOnce(async () => {
        if (changed === 'page') {
          vi.stubGlobal('location', new URL(url + '/new'))
        }

        return { ticket: 'late', index: 0, method: 'model' }
      })
      .mockImplementationOnce(async () => ({ ...policy, web_held: changed === 'control' }))
    const read = vi.fn(async () => false)
    await expect(execution.strategy!.recovery.read('account', read, Boolean, sleep)).rejects.toThrow(/变化/)
    expect(read).toHaveBeenCalledTimes(1)
    execution.finish()
  }
})

it('只悬停唯一菜单，模型未核实或复查仍失败不记为成功，重复读取不再次调用', async () => {
  const { execution, api, guest } = fixture('account', {})
  document.body.insertAdjacentHTML('beforeend', '<header><button>更多</button></header>')
  vi.spyOn(HTMLElement.prototype, 'getClientRects').mockReturnValue([
    new DOMRect(20, 25, 60, 30)
  ] as unknown as DOMRectList)
  Object.defineProperty(document, 'elementFromPoint', {
    configurable: true,
    value: () => document.querySelector('button')
  })
  api.mockImplementation(async path => (path === '/policy' ? policy : { index: 1, method: 'model', ticket: 'menu' }))
  const read = vi.fn(async () => false)

  for (let i = 0; i < 2; i++) {
    await execution.strategy!.recovery.read('account', read, Boolean, sleep)
  }

  expect(guest.sendInputEvent).toHaveBeenCalledExactlyOnceWith({ type: 'mouseMove', x: 50, y: 40 })
  expect(api.mock.calls.filter(([p]) => p === '/worker/web-resolve')).toHaveLength(1)
  expect(api).toHaveBeenCalledWith('/worker/web-observe', expect.objectContaining({ ok: false }))
  execution.finish()
})

it('经验复查失败后停用旧经验并请求一次模型，确认成功后保存', async () => {
  const { execution, api } = fixture('account', {})
  let attempts = 0
  api.mockImplementation(async path => {
    if (path === '/policy') {
      return policy
    }

    if (path === '/worker/web-observe') {
      return { saved: true }
    }

    attempts++

    return { index: 0, method: attempts === 1 ? 'memory' : 'model', ticket: 'attempt-' + attempts }
  })
  const read = vi.fn(async () => attempts === 2)
  expect(await execution.strategy!.recovery.read('read', read, Boolean, sleep)).toBe(true)
  expect(api).toHaveBeenCalledWith('/worker/web-observe', expect.objectContaining({ ok: false, ticket: 'attempt-1' }))
  expect(api).toHaveBeenCalledWith('/worker/web-observe', expect.objectContaining({ ok: true, ticket: 'attempt-2' }))
  expect(attempts).toBe(2)
  execution.finish()
})

it('通知列表仅在允许截图且确认原账号后从结构分析转向视觉恢复', async () => {
  vi.stubGlobal('location', new URL('https://www.xiaohongshu.com/notification'))
  const { execution, guest, api } = fixture('inbox', { kind: 'reply', account_id: 'abc123' })
  document.body.insertAdjacentHTML(
    'beforeend',
    '<nav><a href="https://www.xiaohongshu.com/user/profile/abc123">我</a></nav>'
  )
  vi.spyOn(HTMLElement.prototype, 'getClientRects').mockReturnValue([new DOMRect(20, 25, 60, 30)] as unknown as DOMRectList)
  const capture = vi.fn(async () => ({ resize: () => ({ toDataURL: () => 'mock-shot' }) }))
  Object.assign(guest, { capturePage: capture })
  api.mockImplementation(async (path, body) => {
    if (path === '/policy') {
      return { ...policy, policy: { ...policy.policy, web_visual_controls: true } }
    }

    if (path === '/worker/web-resolve') {
      return (body as { screenshot?: string }).screenshot
        ? { method: 'vision', index: 0, ticket: 'shot' }
        : { method: 'model', index: -1 }
    }

    return { saved: true }
  })
  const read = async () => capture.mock.calls.length > 0
  expect(await execution.strategy!.recovery.read('notifications-reply', read, Boolean, sleep)).toBe(true)
  expect(capture).toHaveBeenCalledTimes(1)
  expect(api).toHaveBeenCalledWith('/worker/web-observe', expect.objectContaining({ ticket: 'shot', ok: true }))
  execution.finish()
})
