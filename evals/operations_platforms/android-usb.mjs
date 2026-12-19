/** Actual SDK client, synthetic Android. No command targets the normal ADB server. */
import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import { createServer } from 'node:net'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import { build } from 'esbuild'

const execute = promisify(execFile)
const bundle = await build({
  stdin: {
    contents: `export * from './android-usb-adb'; export * from './android-usb-session'`,
    resolveDir: fileURLToPath(new URL('../../apps/desktop/electron/', import.meta.url))
  },
  bundle: true, write: false, minify: true, format: 'esm', platform: 'node', target: 'node22'
})
const { createUsbSession, usbAdb } = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))
const sdk = process.argv[2] || 'adb'
const { stdout } = await execute(sdk, ['version'])
const version = stdout.match(/version 1\.0\.(\d+)/)?.[1]
assert.ok(version, 'ADB version unavailable')
const image = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
const replies = new Map([
  ['exec:getprop ro.build.version.sdk', '35\n'],
  ['exec:dumpsys power', 'mWakefulness=Awake\n'],
  ['exec:dumpsys window policy', 'KeyguardServiceDelegate\n  showing=false\n  inputRestricted=false\n  dreaming=false\n'],
  ['exec:dumpsys window displays', 'mCurrentFocus=Window{55a u0 org.example.demo/.Main}\nmFocusedApp=ActivityRecord{bc1 u0 org.example.demo/.Main t1}\n'],
  ['exec:screencap -p', Buffer.from(image, 'base64')]
])
// Platform-Tools 37 quotes each argument following the command name.
for (const [command, result] of [...replies]) {
  const [name, ...args] = command.split(' ')
  replies.set([name, ...args.map(arg => "'" + arg + "'")].join(' '), result)
}
const hex = n => n.toString(16).padStart(4, '0')
let connected = true
let captures = 0
const unexpected = []
const server = createServer(socket => {
  let selected = false
  let bytes = Buffer.alloc(0)
  socket.on('error', () => socket.destroy())
  socket.on('data', chunk => {
    bytes = Buffer.concat([bytes, chunk])
    if (bytes.length > 8192) { return socket.destroy() }
    while (bytes.length >= 4) {
      const length = Number.parseInt(bytes.toString('ascii', 0, 4), 16)
      if (!length || length > 4096) { return socket.destroy() }
      if (bytes.length < length + 4) { return }
      const request = bytes.toString('ascii', 4, length + 4)
      bytes = bytes.subarray(length + 4)
      if (request === 'host:version') {
        socket.end('OKAY0004' + hex(Number(version)))
      } else if (request === 'host:devices-l') {
        const listing = connected ? 'private-serial device usb:1-4 model:Offline_Fixture transport_id:7\n' : ''
        socket.end('OKAY' + hex(Buffer.byteLength(listing)) + listing)
      } else if (request === 'host:transport-id:7') {
        selected = true
        socket.write('OKAY')
      } else if (selected && replies.has(request)) {
        if (request.startsWith('exec:screencap ')) { captures++ }
        socket.write('OKAY')
        socket.end(replies.get(request))
      } else {
        unexpected.push(request)
        socket.end('FAIL0007unknown')
      }
    }
  })
})
await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve))
try {
  const { port } = server.address()
  assert.ok(port > 0 && port !== 5037)
  const run = async (args, signal, maxBuffer) => {
    const response = await execute(sdk, ['-H', '127.0.0.1', '-P', String(port), ...args], {
      encoding: 'buffer', signal, maxBuffer, timeout: 6000, env: { ADB_MDNS_AUTO_CONNECT: '0', PATH: process.env.PATH }
    })
    return response.stdout
  }
  const session = createUsbSession(usbAdb(run))
  const caller = { id: 3, current: () => true, confirm: async () => true }
  const invoke = (action, ticket) => session.invoke(caller, { action, ticket, connectionId: 'local', profile: 'fixture' })
  const inventory = await invoke('list')
  assert.deepEqual(unexpected, [])
  assert.equal(inventory.kind, 'devices', JSON.stringify(inventory))
  assert.equal(inventory.devices.length, 1)
  assert.ok(!JSON.stringify(inventory).includes('private-serial'))
  const { ticket } = inventory.devices[0]
  const phone = await invoke('open', ticket)
  assert.deepEqual(unexpected, [])
  assert.equal(phone.phone?.apiLevel, 35, JSON.stringify(phone))
  assert.equal(captures, 0)
  const frame = await invoke('frame', ticket)
  assert.deepEqual(unexpected, [])
  assert.equal(frame.kind, 'frame', JSON.stringify(frame))
  assert.equal(frame.image, 'data:image/png;base64,' + image)
  connected = false
  assert.equal((await invoke('check', ticket)).kind, 'error')
  assert.equal((await invoke('frame', ticket)).kind, 'error')
  assert.equal(captures, 1)
  console.log('ADB 1.0.' + version, 'USB fixture: enumeration, selection, one frame, disconnect and stale request passed')
} finally {
  server.close()
}
