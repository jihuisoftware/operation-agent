import { host, type PluginContext } from '@hermes/plugin-sdk'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { WritableAtom } from 'nanostores'
import { afterEach, expect, it, vi } from 'vitest'

import { AccountsPage } from './accounts'
import { Assets } from './workbench-widgets'
import { $workspaces, loadWorkspaces, ownerKey, updateManualPlatforms } from './workspace-state'

vi.mock('@hermes/plugin-sdk', async importOriginal => {
  const sdk = await importOriginal<Record<string, unknown>>()
  const { atom } = await import('nanostores')

  return { ...sdk, host: { state: { requestOwner: atom({ connectionId: 'local', profile: 'one' }), gateway: atom('open') } } }
})

const owner = host.state.requestOwner as WritableAtom<{ connectionId: string; profile: string }>
const initial = { connectionId: 'local', profile: 'one' }

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  owner.set(initial)
  $workspaces.set({})
})

function setup(url = 'https://example.org/blog', teaching = false) {
  $workspaces.set({
    [ownerKey(initial)]: {
      selected: { business_id: 'b', topic_id: 't' },
      catalog: {
        current_business_id: 'b',
        run_epoch: 7,
        businesses: [{ id: 'b', name: '业务', category: '', account: 'a', archived: 0, paused: 0 }],
        accounts: [{ id: 'a', identity: '', conflict: '', held: 0, ...(teaching ? {
          manual_platforms: [{ id: 'manual-1', name: '示范站', url }]
        } : {}) }],
        topics: [{ id: 't', business_id: 'b', name: '主题', archived: 0 }]
      }
    }
  })

  const rest = vi.fn(async (path: string): Promise<unknown> => {
    if (path === '/library/assets') {
      const item = { id: 'a'.repeat(64), sha256: 'a'.repeat(64), name: '海边.png', authorized: true }

      return { asset: [item, { ...item, revoked: true, name: '撤回.png' }, { ...item, authorized: false, name: '未授权.png' }] }
    }

    if (path.endsWith('?thumbnail=true')) { return { name: '海边.png', data: 'AA==' } }

    if (path.endsWith('publication-calendar')) {
      return { slots: ['10:00'], timezone: 'Asia/Shanghai', limit: 1, revision: 0 }
    }

    if (path === '/workspaces') {
      return { manual_platforms: [{ id: 'manual-1', name: 'example.org', url }] }
    }

    return { worker_online: false, platforms: [] }
  })

  render(<AccountsPage ctx={{ rest } as unknown as PluginContext} />)

  return rest
}

it('binds a lesson to the selected site and offers only verification after a missing trial receipt', async () => {
  const phone = { name: 'USB', ticket: 'current', apiLevel: 35 }

  const invoke = vi.fn(async ({ action, lesson }: { action: string; lesson?: { operation: string } }) => {
    if (action === 'list') { return { kind: 'devices', devices: [{ ...phone, state: 'device' }] } }

    if (action === 'open') { return { kind: 'connected', phone } }

    if (action === 'lesson') {
      const pending = lesson?.operation === 'begin'

      return { kind: 'lesson', site: 'manual-1', message: '', state: {
        stage: pending ? 'pending' : 'candidate', revision: pending ? 3 : 2, mode: 'title',
        queries: ['q0', 'q1'], origin: 'https://example.org'
      } }
    }

    return { kind: 'closed' }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  setup('https://example.org', true)
  fireEvent.click(await screen.findByText('连接手机'))
  fireEvent.click(await screen.findByText('检查 USB 设备'))
  fireEvent.click(await screen.findByText('只读连接'))
  fireEvent.click(await screen.findByText('关联应用与示范学习'))
  fireEvent.change(screen.getByLabelText('手机应用对应的网站'), { target: { value: 'manual-1' } })
  expect(invoke.mock.calls.some(([args]) => args.action === 'lesson')).toBe(false)
  fireEvent.click(screen.getByText('查看关联记录'))
  await screen.findByText(/在教学场选「书店」/)
  fireEvent.click(screen.getByText('试跑第三组素材'))
  await screen.findByText('仅核对试跑结果')
  expect(screen.queryByText('试跑第三组素材')).toBeNull()
  expect(invoke).toHaveBeenLastCalledWith({
    action: 'lesson', ticket: 'current', connectionId: 'local', profile: 'one',
    scope: { business: 'b', topic: 't', account: 'a', epoch: 7 },
    lesson: { operation: 'begin', site: 'manual-1', revision: 2 }
  })
})

it('sends only the connected phone ticket and active topic when reading shared post counters', async () => {
  const phone = { name: 'USB', ticket: 'current', apiLevel: 35 }

  const invoke = vi.fn(async ({ action }: { action: string }) => {
    if (action === 'list') { return { kind: 'devices', devices: [{ ...phone, state: 'device' }] } }

    if (action === 'open') { return { kind: 'connected', phone } }

    if (action === 'metrics') { return { kind: 'reference', message: '已登记一次' } }

    return { kind: 'closed' }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  setup('https://example.org', true)
  fireEvent.click(await screen.findByText('连接手机'))
  fireEvent.click(await screen.findByText('检查 USB 设备'))
  fireEvent.click(await screen.findByText('只读连接'))
  fireEvent.click(await screen.findByText('接收手机作品计数'))
  fireEvent.click(screen.getByRole('button', { name: '核对本条计数' }))
  await screen.findByText('已登记一次')
  expect(invoke).toHaveBeenLastCalledWith({ action: 'metrics', connectionId: 'local', profile: 'one',
    scope: { business: 'b', topic: 't', account: 'a', epoch: 7 }, ticket: 'current' })
})

it('asks the host to read an article only for a selected site without sending a URL from the renderer', async () => {
  const phone = { name: 'USB', ticket: 'current', apiLevel: 35 }

  const invoke = vi.fn(async ({ action }: { action: string }) => {
    if (action === 'list') { return { kind: 'devices', devices: [{ ...phone, state: 'device' }] } }

    if (action === 'open') { return { kind: 'connected', phone } }

    if (action === 'article') { return { kind: 'reference', message: '已关联同址资料' } }

    return { kind: 'closed' }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  setup('https://example.org', true)
  fireEvent.click(await screen.findByText('连接手机'))
  fireEvent.click(await screen.findByText('检查 USB 设备'))
  fireEvent.click(await screen.findByText('只读连接'))
  fireEvent.click(await screen.findByText('接收手机公开文章'))
  const receive = screen.getByRole('button', { name: '核对手机文章' }) as HTMLButtonElement
  expect(receive.disabled).toBe(true)
  fireEvent.change(screen.getByLabelText(/正文所属网站/), { target: { value: 'manual-1' } })
  expect(invoke.mock.calls.some(([request]) => request.action === 'article')).toBe(false)
  fireEvent.click(receive)
  await screen.findByText('已关联同址资料')
  expect(invoke).toHaveBeenLastCalledWith({ action: 'article', connectionId: 'local', profile: 'one',
    site: 'manual-1', scope: { business: 'b', topic: 't', account: 'a', epoch: 7 }, ticket: 'current' })
})

it('explains that removing a website also removes its phone links without cancelling saved cards', async () => {
  const rest = setup('https://example.org', true)
  fireEvent.click(await screen.findByRole('button', { name: '移除示范站' }))
  const dialog = await screen.findByRole('dialog')
  expect(dialog.textContent).toContain('手机示范')
  expect(dialog.textContent).toContain('手机文章线索')
  expect(dialog.textContent).toContain('存卡')
  fireEvent.click(within(dialog).getByRole('button', { name: '取消' }))
  expect(rest.mock.calls.some(([path]) => path === '/workspaces')).toBe(false)
})

it.each(['card', 'reservation'])('finds a pending %s and offers only its safe action', async kind => {
  const phone = { name: 'USB', ticket: 'current', apiLevel: 35 }

  const invoke = vi.fn(async ({ action }: { action: string }) => {
    if (action === 'list') { return { kind: 'devices', devices: [{ ...phone, state: 'device' }] } }

    if (action === 'open') { return { kind: 'connected', phone } }

    if (action === 'recoveries') {
      return { kind: 'recoveries', pending: [{ site: 'manual-1', kind, card: 'q2', login: 'beta' }] }
    }

    if (action === 'lesson') {
      return { kind: 'lesson', site: 'manual-1', message: '', state: { stage: 'verified', mode: 'title', revision: 4,
        board: { state: 'pending', surface: 'phone', owner: true, card: 'q2', can_cancel: kind === 'reservation' },
        origin: 'https://example.org' } }
    }

    return { kind: 'closed' }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  setup('https://example.org', true)

  for (const label of ['连接手机', '检查 USB 设备', '只读连接', '关联应用与示范学习', '查找这台手机待核对的回执']) {
    fireEvent.click(await screen.findByText(label))
  }

  const reserved = kind === 'reservation'
  fireEvent.click(await screen.findByText('示范站 · 演示账号乙 · 书店 · ' + (reserved ? '尚未授权' : '存卡')))
  const button = await screen.findByText(reserved ? '取消本次领取' : '仅核对存卡回执')
  expect(screen.queryByText(reserved ? '仅核对存卡回执' : '取消本次领取')).toBeNull()
  expect(invoke).toHaveBeenLastCalledWith(expect.objectContaining({
    action: 'lesson', lesson: { site: 'manual-1', operation: 'status', revision: 0 }
  }))
  expect(screen.queryByText('存到手机练习板')).toBeNull()

  if (reserved) {
    fireEvent.click(button)
    await waitFor(() => expect(invoke).toHaveBeenLastCalledWith(expect.objectContaining({
      action: 'lesson', lesson: { site: 'manual-1', operation: 'boardCancel', revision: 4 }
    })))
  }
})

it('offers a separate offline choice and limits lost phone saves to reconciliation', async () => {
  const phone = { name: 'USB', ticket: 'current', apiLevel: 35 }

  const invoke = vi.fn(async ({ action, lesson }: { action: string; lesson?: { operation: string } }) => {
    if (action === 'list') { return { kind: 'devices', devices: [{ ...phone, state: 'device' }] } }

    if (action === 'open') { return { kind: 'connected', phone } }

    if (action !== 'lesson') { return { kind: 'closed' } }
    const state = lesson?.operation === 'boardPhone' ? 'pending' : lesson?.operation === 'boardReceipt' ? 'saved' : 'ready'

    return { kind: 'lesson', site: 'manual-1', message: '', state: {
      stage: 'verified', revision: 4, mode: 'title', queries: ['q0', 'q1'], origin: 'https://example.org',
      board: { state, card: 'q2', owner: true, surface: 'phone' }
    } }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  setup('https://example.org', true)

  for (const label of ['连接手机', '检查 USB 设备', '只读连接', '关联应用与示范学习']) {
    fireEvent.click(await screen.findByText(label))
  }

  fireEvent.change(screen.getByLabelText('手机应用对应的网站'), { target: { value: 'manual-1' } })
  fireEvent.click(screen.getByText('查看关联记录'))
  await screen.findByText('存到网页练习板')
  fireEvent.click(screen.getByText('存到手机练习板'))
  const reconcile = await screen.findByText('仅核对存卡回执')
  expect(screen.queryByText('存到网页练习板')).toBeNull()
  expect(screen.queryByText('存到手机练习板')).toBeNull()
  fireEvent.click(reconcile)
  await screen.findByText(/已存到手机练习板/)
  expect(invoke.mock.calls.filter(([req]) => req.lesson).map(([req]) => req.lesson?.operation))
    .toEqual(['status', 'boardPhone', 'boardReceipt'])
})

it('pauses while a preview is pending, hides late pixels and requires fresh connection after release', async () => {
  const phone = { name: 'USB', ticket: 'current', apiLevel: 35 }
  let finish!: () => void

  const invoke = vi.fn(async ({ action }: { action: string }) => {
    if (action === 'list') { return { kind: 'devices', devices: [{ ...phone, state: 'device' }] } }

    if (action === 'open') { return { kind: 'connected', phone } }

    if (action === 'frame') {
      await new Promise<void>(resolve => { finish = resolve })

      return { kind: 'frame', phone, image: 'data:image/png;base64,AA==', packageName: 'org.demo' }
    }

    if (action === 'pause' || action === 'check') { return { kind: 'connected', phone: { ...phone, control: 'held' } } }

    return { kind: 'closed' }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  setup()
  fireEvent.click(await screen.findByText('连接手机'))
  fireEvent.click(await screen.findByText('检查 USB 设备'))
  fireEvent.click(await screen.findByText('只读连接'))
  fireEvent.click(await screen.findByText('查看一帧画面'))
  fireEvent.click(await screen.findByText('接管手机并暂停账号'))
  await screen.findByText(/已接管。当前手机/)
  expect(invoke).toHaveBeenLastCalledWith({ action: 'pause', connectionId: 'local', profile: 'one', ticket: 'current',
    scope: { business: 'b', topic: 't', account: 'a', epoch: 7 } })
  await act(async () => { finish() })
  expect(screen.queryByRole('img', { name: '手机当前画面' })).toBeNull()
  expect(screen.queryByText('从素材库导出图片')).toBeNull()
  expect(screen.queryByText('查看一帧画面')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '核验并结束接管' }))
  await screen.findByText(/已结束本次手机接管/)
  expect(screen.getByText('检查 USB 设备')).toBeTruthy()
})

it('sends only a scoped image reference after selection and reserves recovery for verification', async () => {
  const phone = { ticket: 'current', name: 'USB 1', apiLevel: 35 }
  let recovery = false

  const invoke = vi.fn(async ({ action }: { action: string }) => {
    if (action === 'list') { return { kind: 'devices', devices: [{ ...phone, state: 'device' }] } }

    if (action === 'open') { return { kind: 'connected', phone: recovery ? { ...phone, pending: 'Download/Operations-test/image.png' } : phone } }

    if (action === 'export' || action === 'verify') {
      return { kind: 'transfer', status: 'saved', phone, location: 'Download/Operations-test/image.png' }
    }

    return { kind: 'closed' }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  const rest = setup()

  const connect = async () => {
    fireEvent.click(await screen.findByRole('button', { name: '检查 USB 设备' }))
    fireEvent.click(await screen.findByRole('button', { name: '只读连接' }))
    await screen.findByText(/已只读连接/)
  }

  fireEvent.click(await screen.findByRole('button', { name: '连接手机' }))
  await connect()
  expect(rest).not.toHaveBeenCalledWith('/library/assets')
  fireEvent.click(screen.getByRole('button', { name: '从素材库导出图片' }))
  const select = await screen.findByLabelText('选择已授权图片')
  expect(select.textContent).not.toMatch(/撤回|未授权/)
  fireEvent.change(select, { target: { value: 'a'.repeat(64) } })
  await waitFor(() => expect(rest).toHaveBeenCalledWith('/assets/' + 'a'.repeat(64) + '?thumbnail=true'))
  expect(invoke.mock.calls.some(([value]) => value.action === 'export')).toBe(false)
  fireEvent.click(screen.getByRole('button', { name: '核对并导出原图' }))
  expect(invoke).toHaveBeenLastCalledWith({ action: 'export', profile: 'one', connectionId: 'local', ticket: 'current',
    asset: { business: 'b', topic: 't', digest: 'a'.repeat(64), covers: false } })
  await screen.findByText(/已核对原图/)
  fireEvent.click(screen.getByRole('button', { name: '断开手机' }))
  recovery = true
  await connect()
  expect(screen.queryByText('从素材库导出图片')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '仅核对传输结果' }))
  await screen.findByText(/已核对原图/)
  expect(invoke).toHaveBeenLastCalledWith({ action: 'verify', profile: 'one', connectionId: 'local', ticket: 'current' })
  expect(invoke.mock.calls.filter(([value]) => value.action === 'export')).toHaveLength(1)
})

it('keeps the phone connected and only offers verification for an interrupted export', async () => {
  const phone = { ticket: 'pending', name: 'USB 1', apiLevel: 35, pending: 'Download/Operations-test/image.png' }
  const checks = ['writing', 'partial', 'incomplete', 'changed', 'missing']

  const invoke = vi.fn(async ({ action }: { action: string }) => {
    if (action === 'list') { return { kind: 'devices', devices: [{ ...phone, state: 'device' }] } }

    if (action === 'open') { return { kind: 'connected', phone } }

    if (action === 'verify') {
      const status = checks.shift()

      return { kind: 'transfer', status, phone: status === 'missing' ? { ...phone, pending: undefined } : phone,
        location: phone.pending }
    }

    return { kind: 'closed' }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  setup()
  fireEvent.click(await screen.findByRole('button', { name: '连接手机' }))
  fireEvent.click(await screen.findByRole('button', { name: '检查 USB 设备' }))
  fireEvent.click(await screen.findByRole('button', { name: '只读连接' }))

  for (const text of [/上次写入结果还不能确认/, /只有临时文件/, /目录仍在/, /内容与素材不符/, /未找到上次导出的目录/]) {
    const verify = await screen.findByRole('button', { name: '仅核对传输结果' })
    expect(screen.queryByText('从素材库导出图片')).toBeNull()
    fireEvent.click(verify)
    await screen.findByText(text)
  }

  expect(screen.queryByText('仅核对传输结果')).toBeNull()
  expect(screen.getByText('从素材库导出图片')).toBeTruthy()
  expect(invoke.mock.calls.map(([req]) => req.action)).toEqual(['list', 'open', ...Array(5).fill('verify')])
})

it('shows cross-device history for one selected image and reuses a verified copy', async () => {
  const phone = { ticket: 'current', name: 'USB 1', label: '1abc2345', apiLevel: 35 }

  const invoke = vi.fn(async ({ action }: { action: string }) => {
    if (action === 'list') { return { kind: 'devices', devices: [{ ...phone, state: 'device' }] } }

    if (action === 'open') { return { kind: 'connected', phone } }

    if (action === 'copies') {
      return { kind: 'copies', copies: [
        { current: true, label: phone.label, channel: 'wifi', status: 'saved', checked: Date.now() },
        { current: false, label: '2abc3456', channel: 'usb', status: 'pending', issue: 'partial', checked: Date.now() },
        { current: false, label: '3abc4567', channel: 'wifi', status: 'changed', issue: 'incomplete', checked: Date.now() }
      ] }
    }

    if (action === 'recheckCopy') { return { kind: 'transfer', status: 'reused', phone, location: 'Download/Operations-test/image.png' } }

    return { kind: 'closed' }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  setup()

  for (const label of ['连接手机', '检查 USB 设备', '只读连接', '从素材库导出图片']) {
    fireEvent.click(await screen.findByText(label))
  }

  fireEvent.change(await screen.findByLabelText('选择已授权图片'), { target: { value: 'a'.repeat(64) } })
  fireEvent.click(await screen.findByText('查看各手机记录'))
  await screen.findByText(/当前手机 1abc2345 · Wi-Fi · 上次核对一致/)
  await screen.findByText(/手机 2abc3456 · USB · 待原手机核对 · 上次仅见临时文件/)
  await screen.findByText(/手机 3abc4567 · Wi-Fi · 上次未找到目标图片/)
  expect(invoke).toHaveBeenLastCalledWith({ action: 'copies', ticket: 'current', profile: 'one', connectionId: 'local',
    asset: { business: 'b', topic: 't', digest: 'a'.repeat(64), covers: false } })
  expect(screen.queryByText('核对并导出原图')).toBeNull()
  fireEvent.click(screen.getByText('仅核对原副本'))
  await screen.findByText(/原副本核对一致，未再次传输/)
  expect(screen.queryByLabelText('各手机传输记录')).toBeNull()
})

it.each(['account', 'consent', 'pause'])('closes visible phone copy history on a change of %s', async reason => {
  const invoke = vi.fn(async () => ({ kind: 'copies',
    copies: [{ current: false, label: 'abcd1234', channel: 'usb', status: 'saved', checked: Date.now() }] }))

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  const rest = setup()
  const digest = 'a'.repeat(64)
  const row = { name: '海边.png', authorized: true, business_id: 'b', topic_id: 't', id: digest, sha256: digest }

  const assets = (revision: string) => <Assets content={[]} ctx={{ rest } as unknown as PluginContext}
    onError={vi.fn()} refresh={vi.fn()} rows={[{ ...row, consent_revision: revision }]} />

  const view = render(assets('a'.repeat(32)))
  fireEvent.click(await screen.findByRole('button', { name: '查看手机记录 · 海边.png' }))
  await screen.findByText(/手机 abcd1234/)

  if (reason === 'consent') {
    view.rerender(assets('b'.repeat(32)))
  } else {
    const changed = structuredClone($workspaces.get())
    const catalog = changed[ownerKey(initial)].catalog!

    if (reason === 'account') { catalog.accounts[0].identity = 'replacement' }
    else { catalog.businesses[0].paused = 1 }

    act(() => $workspaces.set(changed))
  }

  await waitFor(() => expect(screen.queryByText(/手机 abcd1234/)).toBeNull())
  expect(invoke).toHaveBeenCalledOnce()
})

it('shows library receipts on demand without opening a phone and removes them when leaving the local profile', async () => {
  const invoke = vi.fn(async () => ({ kind: 'copies',
    copies: [{ current: false, label: '1abc2345', channel: 'usb', status: 'changed', checked: Date.now() }] }))

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  const rest = setup()
  const digest = 'a'.repeat(64)
  const row = { name: '海边.png', authorized: true, business_id: 'b', topic_id: 't', id: digest, sha256: digest }
  render(<Assets content={[]} ctx={{ rest } as unknown as PluginContext} onError={vi.fn()} refresh={vi.fn()} rows={[row]} />)
  expect(invoke).not.toHaveBeenCalled()
  fireEvent.click(await screen.findByRole('button', { name: '查看手机记录 · 海边.png' }))
  await screen.findByText(/手机 1abc2345 · USB · 原副本内容不符/)
  expect(invoke).toHaveBeenCalledOnce()
  expect(invoke).toHaveBeenCalledWith({ action: 'copies', profile: 'one', connectionId: 'local',
    asset: { business: 'b', topic: 't', digest, covers: false } })
  act(() => owner.set({ connectionId: 'remote', profile: 'one' }))
  await waitFor(() => expect(screen.queryByText(/手机 1abc2345/)).toBeNull())
  expect(screen.queryByText('手机记录')).toBeNull()
})

it('accepts a supplied address for an unknown name and keeps the form open when saving fails', async () => {
  const rest = setup()
  fireEvent.click(await screen.findByRole('button', { name: '添加平台' }))
  fireEvent.change(screen.getByLabelText('平台名称或网址'), { target: { value: '我的社区' } })
  const save = screen.getByRole('button', { name: '确认添加' })
  expect(save.hasAttribute('disabled')).toBe(true)
  fireEvent.change(screen.getByLabelText('平台网址'), { target: { value: 'example.org/forum' } })
  rest.mockRejectedValueOnce(new Error('保存失败'))
  fireEvent.click(save)
  expect((await screen.findByRole('alert')).textContent).toContain('保存失败')
  expect(rest).toHaveBeenCalledWith('/workspaces', expect.objectContaining({
    body: { action: 'add_platform', name: '我的社区', url: 'https://example.org/forum', business_id: 'b', account_id: 'a' }
  }))
  expect(screen.queryByRole('button', { name: '我的社区打开／登录' })).toBeNull()
  expect(save.hasAttribute('disabled')).toBe(false)
})

it.each(['https://books.example/#access_token=ShortcutCanary', 'books.example?code=ShortcutCanary',
  'https://books.example/callback?authCode=ShortcutCanary', 'https://books.example/#one_time_code=ShortcutCanary',
  'https://books.example/callback?next=%253Fapi_key%253DShortcutCanary',
  'https://books.example/reset-password/ShortcutCanary'])('does not submit a temporary platform link %#', async link => {
  const rest = setup()
  fireEvent.click(await screen.findByRole('button', { name: '添加平台' }))
  const primary = screen.getByLabelText('平台名称或网址')
  const confirm = screen.getByRole('button', { name: '确认添加' })
  fireEvent.change(primary, { target: { value: link } })
  expect(confirm.hasAttribute('disabled')).toBe(true)
  expect(screen.getByRole('alert').textContent).toContain('网站首页')
  fireEvent.change(primary, { target: { value: '读书站' } })
  fireEvent.change(screen.getByLabelText('平台网址'), { target: { value: link } })
  expect(confirm.hasAttribute('disabled')).toBe(true)
  fireEvent.click(confirm)
  expect(JSON.stringify(rest.mock.calls)).not.toContain('ShortcutCanary')
})

it('checks a lost addition against a new catalog read without posting twice or trusting a stale refresh', async () => {
  const rest = setup()
  const ctx = { rest } as unknown as PluginContext
  const before = $workspaces.get()[ownerKey(initial)].catalog!
  const page = { id: 'manual-2', name: '我的社区', url: 'https://example.org/forum' }
  fireEvent.click(await screen.findByRole('button', { name: '添加平台' }))
  fireEvent.change(screen.getByLabelText('平台名称或网址'), { target: { value: page.url } })
  fireEvent.change(screen.getByLabelText('显示名称'), { target: { value: page.name } })
  let release!: () => void
  const pause = new Promise<void>(resolve => { release = resolve })
  const read = vi.fn().mockImplementationOnce(() => pause.then(() => before))
  const pending = loadWorkspaces({ ...ctx, rest: read }, initial)

  try {
    rest.mockRejectedValueOnce(new Error('请求超时'))
    fireEvent.click(screen.getByRole('button', { name: '确认添加' }))
    const check = await screen.findByRole('button', { name: '核对是否已添加' })
    rest.mockResolvedValueOnce({ ...before, accounts: [{ ...before.accounts[0], manual_platforms: [page] }] })
    fireEvent.click(check)
    await screen.findByRole('button', { name: '我的社区打开／登录' })
    expect(screen.queryByRole('dialog')).toBeNull()
  } finally {
    await act(async () => { release(); await pending })
  }

  expect(screen.getByRole('button', { name: '我的社区打开／登录' })).toBeTruthy()
  const calls = rest.mock.calls.filter(([path]) => path === '/workspaces')
  expect(calls).toEqual([
    ['/workspaces', expect.objectContaining({ method: 'POST' })],
    ['/workspaces', { owner: expect.objectContaining(initial) }]
  ])
})

it('keeps the form open for a different path or a matching shortcut in another account', async () => {
  const rest = setup()
  const before = $workspaces.get()[ownerKey(initial)].catalog!
  const page = { id: 'manual-1', name: 'example.org', url: 'https://example.org/forum' }
  fireEvent.click(await screen.findByRole('button', { name: '添加平台' }))
  fireEvent.change(screen.getByLabelText('平台名称或网址'), { target: { value: page.url } })
  rest.mockRejectedValueOnce(new Error('请求超时'))
  fireEvent.click(screen.getByRole('button', { name: '确认添加' }))
  const check = await screen.findByRole('button', { name: '核对是否已添加' })
  rest.mockResolvedValueOnce({ ...before, accounts: [
    { ...before.accounts[0], manual_platforms: [{ ...page, url: 'https://example.org/other' }] },
    { ...before.accounts[0], id: 'other', manual_platforms: [page] }
  ] })
  fireEvent.click(check)
  await screen.findByText(/未找到名称和网址都一致的平台/)
  expect(screen.getByRole('dialog')).toBeTruthy()
  expect(screen.getByRole<HTMLButtonElement>('button', { name: '确认添加' }).disabled).toBe(true)
  fireEvent.change(screen.getByLabelText('平台名称或网址'), { target: { value: 'another.example' } })
  expect(screen.queryByRole('button', { name: '核对是否已添加' })).toBeNull()
})

it('shows only the origin of an old private shortcut and asks before repairing it', async () => {
  const home = 'https://books.example:8443/'
  const rest = setup()
  await act(() => updateManualPlatforms(initial, 'a', [
    { id: 'manual-1', name: '示范站', url: home + 'login?token=ShortcutCanary' }
  ]))
  expect(JSON.stringify($workspaces.get())).not.toContain('ShortcutCanary')
  const repair = await screen.findByRole('button', { name: '示范站改用首页' })
  expect(screen.queryByText(/ShortcutCanary/)).toBeNull()
  expect(screen.queryByRole('button', { name: '示范站打开／登录' })).toBeNull()
  fireEvent.click(repair)
  const dialog = await screen.findByRole('dialog', { name: '改用网站首页？' })
  expect(dialog.textContent).toContain(home)
  expect(JSON.stringify(rest.mock.calls)).not.toContain('use_platform_home')
  rest.mockResolvedValueOnce({ manual_platforms: [{ id: 'manual-1', name: '示范站', url: home }] })
  fireEvent.click(within(dialog).getByRole('button', { name: '确认改用首页' }))
  await screen.findByRole('button', { name: '示范站打开／登录' })
  expect(rest).toHaveBeenCalledWith('/workspaces', expect.objectContaining({
    body: { action: 'use_platform_home', id: 'manual-1', url: home, business_id: 'b', account_id: 'a' }
  }))
  expect(JSON.stringify(rest.mock.calls)).not.toContain('ShortcutCanary')
})

it('shows account status independently and rebinds requests when the Profile changes', async () => {
  const rest = setup()
  expect(screen.getByRole('heading', { name: '运营平台' })).toBeTruthy()
  await waitFor(() =>
    expect(rest).toHaveBeenCalledWith('/platforms', {
      owner: { ...initial, account_id: 'a' }
    })
  )
  fireEvent.click(screen.getByRole('button', { name: '添加平台' }))
  const input = screen.getByLabelText('平台名称或网址')
  fireEvent.change(input, { target: { value: 'www.zhihu.com' } })
  expect(screen.getByText('「知乎」已在运营平台中')).toBeTruthy()
  fireEvent.change(input, { target: { value: 'javascript:alert(1)' } })
  expect(screen.getByRole('button', { name: '确认添加' }).hasAttribute('disabled')).toBe(true)
  fireEvent.change(input, { target: { value: 'example.org/blog' } })
  fireEvent.click(screen.getByRole('button', { name: '确认添加' }))
  expect(await screen.findByText('example.org')).toBeTruthy()
  expect(rest).toHaveBeenCalledWith(
    '/workspaces',
    expect.objectContaining({
      owner: expect.objectContaining(initial),
      body: {
        action: 'add_platform',
        name: 'example.org',
        url: 'https://example.org/blog',
        business_id: 'b',
        account_id: 'a'
      }
    })
  )
  act(() => owner.set({ connectionId: 'remote', profile: 'two' }))
  await waitFor(() =>
    expect(rest).toHaveBeenCalledWith('/platforms', {
      owner: { connectionId: 'remote', profile: 'two' }
    })
  )
  expect(screen.queryByText('example.org')).toBeNull()
})

it('loads the saved site icon by origin, reuses it after a remount and falls back on a broken image', async () => {
  const image = 'data:image/png;base64,iVBORw0KGgo='
  const resolveFavicon = vi.fn(async () => image)
  vi.stubGlobal('hermesDesktop', { resolveFavicon })
  const url = 'https://douban.com.example.org/blog?view=personal#private'

  const rest = setup(url)
  fireEvent.click(await screen.findByRole('button', { name: '添加平台' }))
  fireEvent.change(screen.getByLabelText('平台名称或网址'), { target: { value: url } })
  expect(resolveFavicon).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '确认添加' }))
  const row = (await screen.findByRole('button', { name: 'example.org打开／登录' })).parentElement!
  await waitFor(() => expect(row.querySelector('img')?.src).toBe(image))
  expect(resolveFavicon).toHaveBeenCalledWith('https://douban.com.example.org')
  cleanup()
  render(<AccountsPage ctx={{ rest } as unknown as PluginContext} />)
  const restored = (await screen.findByRole('button', { name: 'example.org打开／登录' })).parentElement!
  expect(restored.querySelector('img')?.src).toBe(image)
  expect(resolveFavicon).toHaveBeenCalledTimes(1)
  fireEvent.error(restored.querySelector('img')!)
  expect(restored.querySelector('img')).toBeNull()
  expect(restored.querySelector('.codicon-globe')).toBeTruthy()
})

it('pauses and resumes one catalog version without requesting a new search or losing its verification', async () => {
  const site = 'manual-a'
  const page = { id: site, name: '书库', url: 'https://public.example/' }
  $workspaces.set({ [ownerKey(initial)]: {
    selected: { business_id: 'b', topic_id: 't' },
    catalog: {
      current_business_id: 'b', run_epoch: 8,
      businesses: [{ id: 'b', name: '业务', category: '', account: 'a', archived: 0, paused: 0 }],
      accounts: [{ id: 'a', identity: '', conflict: '', held: 0, manual_platforms: [page] }],
      topics: [{ id: 't', business_id: 'b', name: '图书', archived: 0 }]
    }
  } })
  const item = { site, version: 2, revision: 7, passes: 2, template: { rule: { path: '/search', parameter: 'q', layout: 'list' } } }
  const changes: Record<string, unknown>[] = []

  const rest = vi.fn(async (path: string, options?: { body?: Record<string, unknown> }) => {
    if (path !== '/workspaces/search-lessons?business_id=b&topic_id=t') { return { platforms: [], slots: [], limit: 0 } }

    if (!options?.body) { return { epoch: 8, items: [item] } }
    changes.push(options.body)

    return { ...item, revision: 7 + changes.length, paused: options.body.action === 'pause' }
  })

  const { container } = render(<AccountsPage ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(screen.getByRole('button', { name: '搜索技能' }))
  fireEvent.click(await screen.findByText('停用此技能'))
  await screen.findByText(/已停用 · 保留步骤和验证记录/)
  fireEvent.click(await screen.findByText('恢复此技能'))
  await screen.findByText('已验证 · 仅单次使用')
  expect(changes).toEqual([
    { action: 'pause', epoch: 8, version: 2, revision: 7, site, account: 'a' },
    { action: 'resume', epoch: 8, version: 2, revision: 8, site, account: 'a' }
  ])
  expect(container.querySelector('webview')).toBeNull()
})

it.each(['article', 'region-list'])('shows and copies the selected topic’s %s search scope without opening a guest', async layout => {
  const write = vi.fn(async (_text: string) => {})
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: write } })
  const key = ownerKey(initial)
  const page = { id: 'manual-a', name: '书库', url: 'https://public.example/' }
  $workspaces.set({
    [key]: {
      selected: { business_id: 'b', topic_id: 't' },
      catalog: {
        current_business_id: 'b', run_epoch: 8,
        businesses: [{ id: 'b', name: '业务', category: '', account: 'a', archived: 0, paused: 0 }],
        accounts: [{ id: 'a', identity: '', conflict: '', held: 0, manual_platforms: [page] }],
        topics: [{ id: 't', business_id: 'b', name: '图书', archived: 0 }]
      }
    }
  })

  const quality = {
    trial: { started: 5, success: 2, failed: 3, paused: 0, unknown: 0, running: 0, takeover: 0, blocked: 0, empty: 0,
      no_results: 1, same_results: 1 },
    search: { started: 8, success: 2, failed: 1, paused: 1, unknown: 1, running: 1, takeover: 1, blocked: 1, empty: 1 }
  }

  const template = { schema: 1, intent: 'content.search', surface: 'web',
    rule: { path: '/search', parameter: 'q', layout } }

  const rest = vi.fn(async (path: string) => {
    if (path === '/workspaces/search-lessons?business_id=b&topic_id=t') {
      return { items: [
        { site: page.id, version: 2, passes: 2, blocked: 'layout', quality, article: { version: 1, passes: 2 },
          template: { ...template, origin: page.url, keyword: 'private', permit: 'never-export' } },
        { site: 'removed', version: 3, passes: 2, template }
      ] }
    }

    if (path.endsWith('publication-calendar')) {
      return { slots: ['10:00'], timezone: 'Asia/Shanghai', limit: 1, revision: 0 }
    }

    return { worker_online: true, platforms: [] }
  })

  const { container } = render(<AccountsPage ctx={{ rest } as unknown as PluginContext} />)
  fireEvent.click(screen.getByRole('button', { name: '搜索技能' }))
  expect(await screen.findByText('书库 · 版本 2')).toBeTruthy()

  if (layout === 'region-list') { expect(screen.getByText(/「搜索结果」区的列表/)).toBeTruthy() }
  expect(screen.getByText('已暂停 · 结果布局变化')).toBeTruthy()
  expect(screen.getByText('公开正文 · 版本 1 · 随搜索技能暂停')).toBeTruthy()
  expect(screen.queryByText(/版本 3/)).toBeNull()
  expect(screen.getByText('试跑 · 成功 2/5 次（40%）')).toBeTruthy()
  expect(screen.getByText('失败中有 1 次没有结果，1 次结果与第一次相同')).toBeTruthy()
  expect(screen.getByText('单次搜索 · 成功 2/8 次（25%）')).toBeTruthy()
  expect(screen.getByText(/失败 1.*主动暂停 1.*人工接管 1.*安全拦截 1.*未确认 1.*进行中 1/)).toBeTruthy()
  expect(screen.getByText(/成功中有 1 次为空结果/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '复制搜索模板' }))
  await waitFor(() => expect(write).toHaveBeenCalledOnce())
  expect(JSON.parse(write.mock.calls[0][0])).toEqual(template)
  expect(container.querySelector('webview')).toBeNull()
})

it.each(['remote', 'login'])('removes the phone preview and lease on a %s change', async change => {
  const phone = { name: 'USB 1 · Android', ticket: 'choice', apiLevel: 35 }

  const invoke = vi.fn(async ({ action }: { action: string }) => {
    if (action === 'list') {
      return { kind: 'devices', devices: [{ ...phone, state: 'device' }, { name: 'USB 2', ticket: 'other', state: 'unauthorized' }] }
    }

    if (action === 'open') { return { kind: 'connected', phone } }

    if (action === 'frame') {
      return { kind: 'frame', phone, packageName: 'org.example.demo', image: 'data:image/png;base64,AA==' }
    }

    return { kind: 'closed' }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  const rest = setup()
  fireEvent.click(await screen.findByRole('button', { name: '连接手机' }))
  expect(invoke).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: '检查 USB 设备' }))
  expect(await screen.findByText(/请在手机上允许 USB 调试/)).toBeTruthy()
  expect(screen.getAllByRole('button', { name: '只读连接' })).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: '只读连接' }))
  await screen.findByText(/已只读连接/)
  expect(invoke).toHaveBeenLastCalledWith({ action: 'open', ticket: 'choice', profile: 'one', connectionId: 'local' })
  expect(screen.queryByRole('img', { name: '手机当前画面' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '查看一帧画面' }))
  await screen.findByRole('img', { name: '手机当前画面' })
  expect(JSON.stringify(rest.mock.calls)).not.toMatch(/org.example.demo|data:image|choice/)

  if (change === 'login') {
    const changed = structuredClone($workspaces.get())
    changed[ownerKey(initial)].catalog!.accounts[0].identity = 'new-login'
    act(() => $workspaces.set(changed))
  } else {
    act(() => owner.set({ connectionId: 'remote', profile: 'one' }))
  }

  expect(invoke).toHaveBeenLastCalledWith({ action: 'close', ticket: 'choice', profile: 'one', connectionId: 'local' })
  expect(screen.queryByRole('img', { name: '手机当前画面' })).toBeNull()

  if (change === 'remote') { expect(screen.queryByRole('button', { name: '连接手机' })).toBeNull() }
  else { expect(screen.getByRole('button', { name: '连接手机' })).toBeTruthy() }
})

it('keeps independent phone panels in one window and closes remaining tickets on profile switch', async () => {
  const phones = [{ name: 'USB 1', ticket: 'first', apiLevel: 35 }, { name: 'Wi-Fi 2', ticket: 'second', apiLevel: 34 }]
  let revoke!: (ticket: string) => void
  const listeners = new Set<(ticket: string) => void>()

  const onRevoked = (fn: (ticket: string) => void) => {
    listeners.add(fn)
    revoke = ticket => listeners.forEach(listener => listener(ticket))

    return () => { listeners.delete(fn) }
  }

  const invoke = vi.fn(async ({ action, ticket }: { action: string; ticket?: string }) => {
    if (action === 'list' || action === 'wifi') {
      return { kind: 'devices', devices: [{ ...phones[action === 'list' ? 0 : 1], state: 'device' }] }
    }

    const phone = phones.find(item => item.ticket === ticket)

    if (action === 'frame') { return { kind: 'frame', phone, packageName: 'org.example', image: 'data:image/png;base64,AA==' } }

    return action === 'close' ? { kind: 'closed' } : { kind: 'connected', phone }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke, onRevoked } })
  setup()

  for (const text of ['连接手机', '检查 USB 设备', '只读连接', '再连接一部手机', 'Wi-Fi', '已配对手机', '只读连接']) {
    fireEvent.click(await screen.findByRole('button', { name: text }))
  }

  const left = within(await screen.findByRole('region', { name: '手机连接 · USB 1' }))
  const right = within(await screen.findByRole('region', { name: '手机连接 · Wi-Fi 2' }))
  fireEvent.click(right.getByRole('button', { name: '查看一帧画面' }))
  await right.findByRole('img', { name: '手机当前画面' })
  expect(left.queryByRole('img')).toBeNull()
  expect(invoke).toHaveBeenLastCalledWith(expect.objectContaining({ action: 'frame', ticket: 'second' }))
  act(() => revoke('first'))
  await waitFor(() => expect(screen.queryByRole('region', { name: '手机连接 · USB 1' })).toBeNull())
  expect(right.getByRole('img')).toBeTruthy()
  act(() => owner.set({ connectionId: 'remote', profile: 'other' }))
  expect(invoke).toHaveBeenCalledWith(expect.objectContaining({ action: 'close', ticket: 'second', profile: 'one' }))
  expect(screen.queryByRole('img', { name: '手机当前画面' })).toBeNull()
})

it('retains a throttled connection without replaying the requested operation', async () => {
  const phone = { name: 'USB 1', ticket: 'owned', apiLevel: 35 }

  const invoke = vi.fn(async ({ action }: { action: string }) => {
    if (action === 'list') { return { kind: 'devices', devices: [{ ...phone, state: 'device' }] } }

    if (action === 'frame') { return { kind: 'error', retryAfterMs: 300, message: '操作过于频繁' } }

    return { kind: 'connected', phone }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  setup()

  for (const name of ['连接手机', '检查 USB 设备', '只读连接', '查看一帧画面']) {
    fireEvent.click(await screen.findByRole('button', { name }))
  }

  await screen.findByText('操作过于频繁')
  expect(screen.getByRole('button', { name: '断开手机' })).toBeTruthy()
  expect(invoke.mock.calls.map(([req]) => req.action)).toEqual(['list', 'open', 'frame'])
})

it('disconnects immediately and drops a late phone frame', async () => {
  const phone = { name: 'USB 1', ticket: 'choice', apiLevel: 35 }
  let deliver!: (value: unknown) => void

  const invoke = vi.fn(async ({ action }: { action: string }) => {
    if (action === 'list') { return { kind: 'devices', devices: [{ ...phone, state: 'device' }] } }

    if (action === 'open') { return { kind: 'connected', phone } }

    if (action === 'frame') { return new Promise(resolve => { deliver = resolve }) }

    return { kind: 'closed' }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  setup()
  fireEvent.click(await screen.findByRole('button', { name: '连接手机' }))
  fireEvent.click(screen.getByRole('button', { name: '检查 USB 设备' }))
  fireEvent.click(await screen.findByRole('button', { name: '只读连接' }))
  fireEvent.click(await screen.findByRole('button', { name: '查看一帧画面' }))
  fireEvent.click(screen.getByRole('button', { name: '断开手机' }))
  await act(async () => deliver({ kind: 'frame', phone, packageName: 'org.example.demo', image: 'data:image/png;base64,AA==' }))
  expect(screen.queryByRole('img', { name: '手机当前画面' })).toBeNull()
  expect(screen.getByRole('button', { name: '检查 USB 设备' })).toBeTruthy()
})

it('only pairs after explicit submit, immediately clears the code and never forwards it to the gateway', async () => {
  let reply!: (result: unknown) => void

  const invoke = vi.fn(async ({ action }: { action: string }) => {
    if (action === 'pair') { return new Promise(resolve => { reply = resolve }) }

    return { kind: 'devices', devices: [], cleanup: {
      at: Date.now(), copies: 2, teaching: true, pending: true, held: true
    } }
  })

  vi.stubGlobal('hermesDesktop', { androidUsb: { invoke } })
  const rest = setup()
  fireEvent.click(await screen.findByRole('button', { name: '连接手机' }))
  fireEvent.click(screen.getByRole('button', { name: 'Wi-Fi' }))
  expect(invoke).not.toHaveBeenCalled()
  const address = screen.getByLabelText('配对地址和端口') as HTMLInputElement
  const code = screen.getByLabelText('六位配对码') as HTMLInputElement
  expect(code.type).toBe('password')
  fireEvent.change(address, { target: { value: '192.168.1.18:31001' } })
  fireEvent.change(code, { target: { value: '001234' } })
  fireEvent.click(screen.getByRole('button', { name: '配对新手机' }))
  expect(invoke).toHaveBeenCalledWith(expect.objectContaining({
    action: 'pair', connectionId: 'local', profile: 'one', address: '192.168.1.18:31001', code: '001234'
  }))
  expect(code.value).toBe('')
  expect(address.value).toBe('')
  await act(async () => reply({ kind: 'devices', devices: [
    { name: 'Wi-Fi 手机 · 1234abcd', ticket: 'wireless', state: 'device', wireless: true }
  ] }))
  expect(screen.getByText(/配对成功/)).toBeTruthy()
  expect(invoke).toHaveBeenCalledTimes(1)
  fireEvent.click(screen.getByRole('button', { name: '解除绑定' }))
  await screen.findByText(/已解除应用内绑定/)
  expect(screen.getByText(/已移除 2 条素材核对记录/)).toBeTruthy()
  expect(screen.getByText(/保留了待核对传输/)).toBeTruthy()
  expect(screen.getByText(/人工接管仍保留/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '已配对手机' }))
  await screen.findByText(/上次解绑时/)
  expect(invoke).toHaveBeenLastCalledWith({ action: 'wifi', connectionId: 'local', profile: 'one' })
  expect(invoke).toHaveBeenCalledWith({ action: 'forget', connectionId: 'local', profile: 'one', ticket: 'wireless' })
  expect(JSON.stringify(rest.mock.calls)).not.toMatch(/001234|192\.168|wireless/)
})
