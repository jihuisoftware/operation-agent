/** Launch an isolated Electron shell with the production preload and IPC handler.
 * The device adapter, asset responses and native prompt responses are simulated. */
import assert from 'node:assert/strict'
import { createHash, randomUUID } from 'node:crypto'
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
const image = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
const digest = createHash('sha256').update(Buffer.from(image, 'base64')).digest('hex')
const asset = { business: '1'.repeat(32), topic: '2'.repeat(32), digest, covers: false }
const simulateFocus = process.argv.includes('--simulate-focus')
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
          devices: async () => [
            { model: 'Test', serial: 'PRIVATE', state: 'device', transport: '7', port: 'usb' },
            { model: 'Second', serial: 'PRIVATE2', state: 'device', transport: '9', port: 'usb2' }
          ],
          wifi: {
            checkAddress: () => {},
            pair: async () => ({ serial: 'PRIVATE', guid: 'adb-PRIVATE-TnSdi9' }),
            resolve: async matches => {
              if (!matches('PRIVATE', 'adb-PRIVATE-TnSdi9')) throw new Error('identity')
              return { serial: 'PRIVATE', wifi: 'fixture', transport: '8' }
            }
          },
          inspect: async device => device.transport === '9' ? 31 : 35,
          screen: async () => ({ packageName: 'org.example.demo', windowId: '01' }),
          files: {
            write: async (device, signal, copy, bytes) => {
              if (device.transport !== '8' || copy.digest !== '${digest}' || bytes.toString('base64') !== '${image}') throw new Error('copy')
              globalThis.writes++
            },
            probe: async () => 'saved'
          },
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
      globalThis.writes = 0
      const dispatch = async (request, connection) => {
        if (connection !== 'local' || request.profile !== 'demo') throw new Error('scope')
        if (request.path === '/api/plugins/operations/workspaces/phone-control' && request.method === 'POST') {
          const { action, id } = request.body
          if (action === 'pause') globalThis.hold = id
          if (!id || id !== globalThis.hold) throw new Error('control')
          if (action === 'release') globalThis.hold = null
          return { state: globalThis.hold ? 'held' : 'released' }
        }
        if (request.method !== 'GET') throw new Error('method')
        if (request.path === '/api/plugins/operations/workspaces') return {
          current_business_id: '${asset.business}', run_epoch: 1,
          businesses: [{ id: '${asset.business}', name: '业务', paused: 0, archived: 0 }],
          topics: [{ id: '${asset.topic}', business_id: '${asset.business}', archived: 0, name: '主题' }]
        }
        const query = '?business_id=${asset.business}&topic_id=${asset.topic}'
        if (request.path === '/api/plugins/operations/library/assets' + query + '&phone_export=true&record=${digest}') {
          return { phone_export: 'a'.repeat(64), asset: [{ id: '${digest}', sha256: '${digest}', name: 'demo.png', authorized: true,
            business_id: '${asset.business}', topic_id: '${asset.topic}' }] }
        }
        if (request.path === '/api/plugins/operations/assets/${digest}' + query) return { name: 'demo.png', data: '${image}' }
        throw new Error('asset')
      }
      installAndroidUsb({ rendererUrl: pathToFileURL(html).href, chatWindow: w => w === win, route: () => route, dispatch })
      globalThis.prompts = []
      dialog.showMessageBox = async (parent, options) => {
        if (parent !== win || options.defaultId !== 0 || options.cancelId !== 0) throw new Error('invalid prompt')
        if (options.title === '核对手机原图' && options.buttons[1] !== '保存到手机') throw new Error('expected save prompt')
        globalThis.prompts.push(options.title)
        return { response: 1 }
      }
      await win.loadFile(html)
      win.focus()
      if (${simulateFocus}) win.isFocused = () => Boolean(globalThis.fixtureFocus)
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
  if (!simulateFocus) await desktop.evaluate(async ({ BrowserWindow }) => {
    const win = BrowserWindow.getAllWindows()[0]
    if (win.isVisible() && win.isFocused()) return
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('Test window lacks native focus')), 8000)
      win.once('focus', () => { clearTimeout(timer); resolve() })
      win.show()
      win.focus()
    })
  })
  if (!simulateFocus) await page.waitForFunction(() => document.hasFocus(), null, { timeout: 8000 })
  const call = (action, fields = {}) => page.evaluate(body => window.hermesDesktop.androidUsb.invoke(body),
    { profile: 'demo', connectionId: 'local', action, ...fields })
  if (simulateFocus) {
    assert.equal((await call('list')).kind, 'error')
    await desktop.evaluate(() => { globalThis.fixtureFocus = true })
    console.log('Window focus simulated for this run, including unfocused denial')
  }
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
  assert.equal((await call('export', { ticket: wifi, asset, path: '/tmp' })).kind, 'error')
  const transfer = await call('export', { ticket: wifi, asset })
  assert.equal(transfer.status, 'saved', JSON.stringify(transfer))
  assert.ok(!JSON.stringify(transfer).includes('a'.repeat(64)), 'Export binding reached the renderer')
  assert.equal(await desktop.evaluate(() => globalThis.writes), 1)
  const mixed = await call('list')
  assert.equal(mixed.devices[0].state, 'occupied')
  const other = mixed.devices[1].ticket
  assert.equal((await call('open', { ticket: other })).phone.apiLevel, 31)
  const connected = await Promise.all([wifi, other].map(ticket => call('check', { ticket })))
  assert.deepEqual(connected.map(result => result.phone.ticket), [wifi, other])
  const scope = { business: asset.business, topic: asset.topic, account: '3'.repeat(32), epoch: 1 }
  const paused = await call('pause', { ticket: wifi, scope })
  assert.equal(paused.phone.control, 'held')
  assert.ok(!JSON.stringify(paused).includes(await desktop.evaluate(() => globalThis.hold)))
  await page.evaluate(() => {
    globalThis.revoked = []
    window.hermesDesktop.androidUsb.onRevoked(ticket => { globalThis.revoked.push(ticket) })
  })
  await desktop.evaluate(({ powerMonitor }) => { powerMonitor.emit('lock-screen') })
  await page.waitForFunction(() => globalThis.revoked.length === 2, null, { timeout: 3000 })
  assert.deepEqual((await page.evaluate(() => globalThis.revoked)).sort(), [other, wifi].sort())
  assert.equal((await call('frame', { ticket: wifi })).kind, 'error')
  assert.equal((await call('frame', { ticket: other })).kind, 'error')
  // Give the same window a fresh rate-limit interval for the explicit revalidation.
  await new Promise(resolve => setTimeout(resolve, 10100))
  const cable = (await call('list')).devices[0].ticket
  assert.equal((await call('open', { ticket: cable })).phone.control, 'held')
  assert.equal((await call('resume', { ticket: cable })).kind, 'closed')
  assert.equal(await desktop.evaluate(() => globalThis.hold), null)
  assert.equal((await call('frame', { ticket: cable })).kind, 'error')
  const known = await call('wifi')
  const removed = await call('forget', { ticket: known.devices[0].ticket })
  assert.deepEqual(removed.devices, [])
  assert.equal(removed.cleanup.copies, 1)
  assert.doesNotMatch(JSON.stringify(removed), /PRIVATE|012345|192\.168|Operations-/)
  assert.deepEqual((await call('wifi')).cleanup, removed.cleanup)
  assert.equal(await desktop.evaluate(() => globalThis.writes), 1)
  assert.deepEqual(await desktop.evaluate(() => globalThis.prompts.slice(2)),
    ['无线调试配对', '连接 Android 手机', '核对手机原图', '连接 Android 手机', '连接 Android 手机', '结束手机接管', '解除手机绑定'])
  await desktop.evaluate(() => globalThis.dial('remote'))
  assert.equal((await call('list')).kind, 'error')
  console.log('Electron Android: two tickets in one sandboxed window, USB and Wi-Fi, scoped export, lock revocation, unbind and remote denial passed')
} finally {
  if (desktop) await desktop.close()
  await rm(temp, { recursive: true, force: true })
}
