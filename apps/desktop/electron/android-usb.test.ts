import { EventEmitter } from 'node:events'

import { expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  devices: vi.fn(async () => [{ model: 'Test', serial: 'not public', state: 'device', transport: '7', port: 'p' }]),
  confirm: vi.fn(async () => ({ response: 1 })),
  handle: vi.fn(),
  fromWebContents: vi.fn(),
  monitor: vi.fn(),
  once: vi.fn()
}))

vi.mock('electron', () => ({
  app: { once: mocks.once, getPath: () => 'android-synthetic-empty-data' },
  BrowserWindow: { fromWebContents: mocks.fromWebContents },
  dialog: { showMessageBox: mocks.confirm },
  ipcMain: { handle: mocks.handle },
  powerMonitor: { on: mocks.monitor }
}))
vi.mock('./android-usb-adb', async importOriginal => ({
  ...await importOriginal<Record<string, unknown>>(),
  usbAdb: () => ({ devices: mocks.devices, inspect: async () => 35, validate: async () => {} })
}))

import { dropUsbSession, installAndroidUsb, rememberUsbDial, retireAndroidProfile } from './android-usb'

it('binds IPC to the actual local dial, trusted main frame and live window route', async () => {
  const win = { isDestroyed: () => false, isVisible: () => true, isFocused: () => true }
  mocks.fromWebContents.mockReturnValue(win)
  const url = 'file:///app/renderer/index.html'
  const frame = { url }
  const sender = Object.assign(new EventEmitter(), { id: 9, send: vi.fn(), isDestroyed: () => false, getType: () => 'window', mainFrame: frame })
  const event = { senderFrame: frame, sender }
  const body = { action: 'list', connectionId: 'local', profile: 'shop' }
  const route = { connectionId: 'local', profile: 'shop', registryScoped: true }
  installAndroidUsb({ rendererUrl: url, chatWindow: value => Object.is(value, win), route: () => route })
  const handler = mocks.handle.mock.calls.find(([channel]) => channel === 'hermes:android-usb')![1]
  const dial = (mode: string) => rememberUsbDial(sender as unknown as Electron.WebContents, 'shop', mode)

  try {
    expect((await handler(event, body)).kind).toBe('error')
    dial('remote')
    expect((await handler(event, body)).kind).toBe('error')
    dial('local')
    expect((await handler({ ...event, senderFrame: { url } }, body)).kind).toBe('error')
    frame.url = 'https://elsewhere.example/'
    expect((await handler(event, body)).kind).toBe('error')
    frame.url = url
    route.connectionId = 'remote'
    expect((await handler(event, body)).kind).toBe('error')
    route.connectionId = 'local'
    expect((await handler(event, { ...body, profile: 'other' })).kind).toBe('error')
    expect((await handler(event, { ...body, shell: 'custom' })).kind).toBe('error')
    expect(mocks.devices).not.toHaveBeenCalled()

    const connect = async () => {
      const { devices } = await handler(event, body)
      const ticket = devices[0].ticket
      expect((await handler(event, { ...body, action: 'open', ticket })).kind).toBe('connected')
      expect(mocks.confirm).toHaveBeenCalledWith(win, expect.objectContaining({ defaultId: 0, cancelId: 0 }))

      return { ...body, action: 'check', ticket }
    }

    const first = await connect()
    dropUsbSession(sender.id)
    expect((await handler(event, first)).kind).toBe('error')
    const next = await connect()
    mocks.monitor.mock.calls.find(([key]) => key === 'lock-screen')![1]()
    expect(sender.send).toHaveBeenCalledWith('hermes:android-usb:revoked', next.ticket)
    expect((await handler(event, next)).kind).toBe('error')
    retireAndroidProfile('shop')
    expect((await handler(event, body)).kind).toBe('error')
    dial('local')
    const last = await connect()
    sender.emit('did-start-navigation', { isMainFrame: true, isSameDocument: false })
    expect((await handler(event, last)).kind).toBe('error')
    expect((await handler(event, body)).kind).toBe('error')
  } finally {
    mocks.once.mock.calls.find(([key]) => key === 'before-quit')![1]()
  }
})
