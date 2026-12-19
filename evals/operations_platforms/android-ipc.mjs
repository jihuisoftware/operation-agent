/** Launch an isolated Electron shell with the production preload and IPC handler.
 * Only the device adapter and native prompt responses are simulated. */
import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { _electron as electron } from '@playwright/test'
import { build } from 'esbuild'
import executablePath from 'electron'

const root = fileURLToPath(new URL('../../apps/desktop/electron/', import.meta.url))
const temp = await mkdtemp(path.join(tmpdir(), 'operations-usb-'))
const main = path.join(temp, 'main.cjs')
const common = { bundle: true, minify: true, format: 'cjs', platform: 'node', target: 'node22', external: ['electron'] }
let desktop
try {
  await writeFile(path.join(temp, 'index.html'), '<!doctype html><meta charset="utf-8"><title>USB 离线验证</title>')
  await build({ ...common, entryPoints: [path.join(root, 'preload.ts')], outfile: path.join(temp, 'preload.cjs') })
  const stub = {
    name: 'synthetic-android-only',
    setup(api) {
      api.onResolve({ filter: /android-usb-adb$/ }, () => ({ path: 'android-fixture', namespace: 'fixture' }))
      api.onLoad({ filter: /.*/, namespace: 'fixture' }, () => ({ contents: `
        export class UsbError extends Error {}
        export const usbAdb = () => ({
          devices: async () => [{ model: 'Test', serial: 'PRIVATE', state: 'device', transport: '7', port: 'usb' }],
          wifi: {
            checkAddress: () => {},
            pair: async () => ({ serial: 'PRIVATE', guid: 'adb-PRIVATE-TnSdi9' }),
            resolve: async matches => {
              if (!matches('PRIVATE', 'adb-PRIVATE-TnSdi9')) throw new Error('identity')
              return { serial: 'PRIVATE', wifi: 'fixture', transport: '8' }
            }
          },
          inspect: async () => 35,
          validate: async () => {},
          preview: async (_device, _signal, confirm) => await confirm('org.example.demo')
            ? { image: 'synthetic-frame', packageName: 'org.example.demo' } : null
        })
      ` }))
    }
  }
  const source = `
    import { app, BrowserWindow, dialog, ipcMain } from 'electron'
    import { pathToFileURL } from 'node:url'
    import path from 'node:path'
    import { installAndroidUsb, rememberUsbDial } from './android-usb'
    app.setPath('userData', __dirname)
    for (const key of ['translucency:support', 'hud:windowing', 'feature-flags', 'skin:local']) {
      ipcMain.on('hermes:' + key, event => { event.returnValue = {} })
    }
    app.whenReady().then(async () => {
      const html = path.join(__dirname, 'index.html')
      const win = new BrowserWindow({ width: 380, height: 240, webPreferences: {
        preload: path.join(__dirname, 'preload.cjs'), sandbox: true, contextIsolation: true, nodeIntegration: false
      } })
      const route = { profile: 'demo', connectionId: 'local', registryScoped: true }
      installAndroidUsb({ rendererUrl: pathToFileURL(html).href, chatWindow: w => w === win, route: () => route })
      globalThis.prompts = []
      dialog.showMessageBox = async (parent, options) => {
        if (parent !== win || options.defaultId !== 0 || options.cancelId !== 0) throw new Error('invalid prompt')
        globalThis.prompts.push(options.title)
        return { response: 1 }
      }
      await win.loadFile(html)
      win.focus()
      globalThis.dial = mode => rememberUsbDial(win.webContents, 'demo', mode)
      globalThis.dial('local')
    })
  `
  await build({ ...common, stdin: { contents: source, resolveDir: root }, outfile: main, plugins: [stub] })
  desktop = await electron.launch({
    executablePath, args: ['--user-data-dir=' + path.join(temp, 'user'), main],
    env: { ...process.env, ELECTRON_RUN_AS_NODE: '' }, timeout: 20000
  })
  const page = await desktop.firstWindow({ timeout: 12000 })
  await page.waitForFunction(() => document.title === 'USB 离线验证' && Boolean(window.hermesDesktop?.androidUsb), null, { timeout: 10000 })
  await desktop.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].focus())
  await page.waitForFunction(() => document.hasFocus(), null, { timeout: 8000 })
  const call = (action, fields = {}) => page.evaluate(body => window.hermesDesktop.androidUsb.invoke(body),
    { profile: 'demo', connectionId: 'local', action, ...fields })
  assert.equal((await call('list', { profile: 'different' })).kind, 'error')
  assert.equal((await call('shell')).kind, 'error')
  const list = await call('list')
  assert.equal(list.kind, 'devices', JSON.stringify(list))
  assert.ok(!JSON.stringify(list).includes('PRIVATE'))
  const { ticket } = list.devices[0]
  assert.equal((await call('open', { ticket })).phone.apiLevel, 35)
  assert.equal((await call('frame', { ticket })).image, 'synthetic-frame')
  assert.deepEqual(await desktop.evaluate(() => globalThis.prompts), ['连接 Android 手机', '查看手机画面'])
  assert.equal((await call('close', { ticket })).kind, 'closed')
  assert.equal((await call('frame', { ticket })).kind, 'error')
  const registered = await call('pair', { ticket: randomUUID(), address: '192.168.42.11:35211', code: '012345' })
  assert.equal(registered.kind, 'devices')
  assert.doesNotMatch(JSON.stringify(registered), /PRIVATE|012345|192\.168/)
  const wifi = registered.devices[0].ticket
  assert.equal((await call('open', { ticket: wifi })).phone.apiLevel, 35)
  await page.evaluate(() => {
    window.hermesDesktop.androidUsb.onRevoked(ticket => { globalThis.revoked = ticket })
  })
  await desktop.evaluate(({ powerMonitor }) => { powerMonitor.emit('lock-screen') })
  await page.waitForFunction(ticket => globalThis.revoked === ticket, wifi, { timeout: 3000 })
  assert.equal((await call('frame', { ticket: wifi })).kind, 'error')
  const known = await call('wifi')
  assert.deepEqual((await call('forget', { ticket: known.devices[0].ticket })).devices, [])
  assert.deepEqual(await desktop.evaluate(() => globalThis.prompts.slice(2)), ['无线调试配对', '连接 Android 手机', '解除手机绑定'])
  await desktop.evaluate(() => globalThis.dial('remote'))
  assert.equal((await call('list')).kind, 'error')
  console.log('Electron Android: sandboxed preload, owner checks, USB, Wi-Fi, lock notification, unbind and remote denial passed')
} finally {
  if (desktop) await desktop.close()
  await rm(temp, { recursive: true, force: true })
}
