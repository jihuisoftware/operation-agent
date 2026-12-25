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
  const command: BrowserCommand = { id: 'test', kind, payload: { ...payload, policy_version: 1 },
    web_method: hybrid ? 'hybrid' : undefined, expires: Date.now() / 1000 + 100 }
  const execution = new BrowserExecution(command, guest)
  const api = vi.fn(async (path: string, _body?: unknown): Promise<unknown> => {
    if (path === '/policy') {return policy}
    if (path === '/worker/web-resolve') {return { method: 'model', index: 0, ticket: 'proof' }}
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
  ['account', {readonly_inventory:'xiaohongshu_collection'}], ['account', {readonly_inventory:'xiaohongshu_metrics'}],
  ['publish', {}], ['verify', {kind:'publish'}], ['interact', {kind:'reply'}], ['message_review', {source:'reply',verify_only:true}],
  ['inbox', {kind:'comment'}], ['account', {wake_probe:true}]
])('混合网页任务 %s 通过原读取确认恢复后才学习', async (kind,payload) => {
  const { execution, api, guest } = fixture(kind, payload)
  let reads = 0
  const read = async () => ++reads >= 14
  expect(await waitForRead(read, Boolean, 10000, false, sleep, execution)).toBe(true)
  expect(api).toHaveBeenCalledWith('/worker/web-resolve', expect.objectContaining({task:'recovery',command_id:'test'}))
  expect(api).toHaveBeenCalledWith('/worker/web-observe', expect.objectContaining({ok:true, ticket:'proof'}))
  expect(guest.sendInputEvent).not.toHaveBeenCalled()
  execution.finish()
})

it('普通模式和敏感页面不外发页面，完成提交后不再触发控件定位', async () => {
  for (const hybrid of [false, true]) {
    const { execution, api } = fixture('publish', {}, hybrid)
    if (hybrid) { document.body.insertAdjacentHTML('beforeend','<input type=password>') }
    let reads = 0
    await waitForRead(async () => ++reads >= 15, Boolean, 5000, false, sleep, execution)
    expect(api.mock.calls.filter(([p]) => p === '/worker/web-resolve')).toHaveLength(0)
    await execution.submission()
    expect(await execution.strategy?.recover('editor','editor','me',sleep)).toBeFalsy()
    execution.finish()
  }
})
