/** Actual SDK client, synthetic Android. No command targets the normal ADB server. */
import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import { mkdtemp, rm } from 'node:fs/promises'
import { createServer } from 'node:net'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import { build } from 'esbuild'

const execute = promisify(execFile)
const bundle = await build({
  stdin: {
    contents: `export * from './android-bindings'; export * from './android-usb-adb'; export * from './android-usb-session'`,
    resolveDir: fileURLToPath(new URL('../../apps/desktop/electron/', import.meta.url))
  },
  bundle: true, write: false, minify: true, format: 'esm', platform: 'node', target: 'node22'
})
const { androidBindings, createUsbSession, usbAdb } = await import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))
const sdk = process.argv[2] || 'adb'
const { stdout } = await execute(sdk, ['version'])
const version = stdout.match(/version 1\.0\.(\d+)/)?.[1]
assert.ok(version, 'ADB version unavailable')
const image = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
const digest = createHash('sha256').update(Buffer.from(image, 'base64')).digest('hex')
const asset = { business: '1'.repeat(32), topic: '2'.repeat(32), digest, covers: false }
const scope = { business: asset.business, topic: asset.topic, account: '3'.repeat(32), epoch: 1 }
let hold
const dispatch = async ({ path, method, body }) => {
  if (path === '/api/plugins/operations/workspaces/phone-control') {
    assert.equal(method, 'POST')
    if (body.action === 'pause') hold = body.id
    assert.equal(body.id, hold)
    if (body.action === 'release') hold = null
    return { state: hold ? 'held' : 'released' }
  }
  if (path === '/api/plugins/operations/workspaces') return {
    current_business_id: asset.business, run_epoch: 1,
    businesses: [{ id: asset.business, name: '业务', paused: 0, archived: 0 }],
    topics: [{ id: asset.topic, business_id: asset.business, archived: 0, name: '主题' }]
  }
  return path.startsWith('/api/plugins/operations/library/assets?')
    ? { asset: [{ authorized: true, id: digest, sha256: digest, name: 'demo.png', business_id: asset.business, topic_id: asset.topic }] }
    : { name: 'demo.png', data: image }
}
let received = Buffer.alloc(0)
let writes = 0
function packet(channel, data) {
  const header = Buffer.alloc(5)
  header[0] = channel
  header.writeUInt32LE(data.length, 1)
  return Buffer.concat([header, data])
}
const replies = new Map([
  ['exec:getprop ro.serialno', 'private-serial\n'],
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
const address = '192.168.42.11:35211'
const code = '012345'
const guid = 'adb-private-serial-TnSdi9'
const service = guid + '._adb-tls-connect._tcp'
let wifi = false
const answer = (socket, text) => socket.end('OKAY' + hex(Buffer.byteLength(text)) + text)
const unexpected = []
const server = createServer(socket => {
  let selected = false
  let uploading = false
  let bytes = Buffer.alloc(0)
  socket.on('error', () => socket.destroy())
  socket.on('data', chunk => {
    bytes = Buffer.concat([bytes, chunk])
    if (bytes.length > 8192) { return socket.destroy() }
    if (uploading) {
      while (bytes.length >= 5) {
        const type = bytes[0]
        const size = bytes.readUInt32LE(1)
        if (bytes.length < size + 5) { return }
        if (type === 0) { received = Buffer.concat([received, bytes.subarray(5, size + 5)]) }
        bytes = bytes.subarray(5 + size)
        if (type === 4) {
          socket.write(packet(1, Buffer.from('saved\n')))
          return socket.end(packet(3, Buffer.from([0])))
        }
      }
      return
    }
    while (bytes.length >= 4) {
      const length = Number.parseInt(bytes.toString('ascii', 0, 4), 16)
      if (!length || length > 4096) { return socket.destroy() }
      if (bytes.length < length + 4) { return }
      const request = bytes.toString('ascii', 4, length + 4)
      bytes = bytes.subarray(length + 4)
      if (request === 'host:version') {
        socket.end('OKAY0004' + hex(Number(version)))
      } else if (/^host-transport-id:[78]:features$/.test(request)) {
        answer(socket, 'shell_v2')
      } else if (selected && request.startsWith('shell,v2,') && request.includes(':cd /sdcard/Download && mkdir Operations-')) {
        uploading = true
        writes++
        socket.write('OKAY')
      } else if (selected && request.startsWith('exec:sh ') && request.includes('sha256sum image.png')) {
        socket.write('OKAY')
        socket.end(createHash('sha256').update(received).digest('hex') + '\n')
      } else if (request === 'host:pair:' + code + ':' + address) {
        answer(socket, 'Successfully paired to ' + address + ' [guid=' + guid + ']')
      } else if (request === 'host:mdns:services') {
        answer(socket, guid + '\t_adb-tls-connect._tcp\t192.168.42.11:37111\n')
      } else if (request === 'host:connect:' + service) {
        wifi = true
        answer(socket, 'connected to ' + service)
      } else if (request === 'host:devices-l') {
        const listing = connected ? 'private-serial device usb:1-4 model:Offline_Fixture transport_id:7\n' : ''
        answer(socket, listing + (wifi ? service + ' device model:Offline_Fixture transport_id:8\n' : ''))
      } else if (request === 'host:transport-id:7' || (wifi && request === 'host:transport-id:8')) {
        selected = true
        socket.write('OKAY')
      } else if (selected && replies.has(request)) {
        if (request.startsWith('exec:screencap ')) { captures++ }
        socket.write('OKAY')
        socket.end(replies.get(request))
      } else {
        unexpected.push(request.startsWith('host:pair') ? 'unexpected pair format' : request)
        socket.end('FAIL0007unknown')
      }
    }
  })
})
await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve))
const temp = await mkdtemp(path.join(tmpdir(), 'android-loopback-'))
try {
  const { port } = server.address()
  assert.ok(port > 0 && port !== 5037)
  const run = async (args, signal, maxBuffer, secret) => {
    assert.ok(!args.includes(code))
    const pending = execute(sdk, ['-H', '127.0.0.1', '-P', String(port), ...args], {
      encoding: 'buffer', signal, maxBuffer, timeout: 6000, env: { ADB_MDNS_AUTO_CONNECT: '0', PATH: process.env.PATH }
    })
    if (secret) pending.child.stdin.end(secret)
    return (await pending).stdout
  }
  const devices = androidBindings(() => path.join(temp, 'devices.json'))
  const session = createUsbSession(usbAdb(run, () => [{ address: '192.168.42.9', netmask: '255.255.255.0' }]), Date.now, devices)
  const caller = { id: 3, current: () => true, confirm: async () => true, authorize: async () => true, dispatch,
    confirmExport: async () => true, confirmResume: async (_name, app) => app === 'org.example.demo' }
  const invoke = (action, ticket) => session.invoke(caller, { action, ticket, connectionId: 'local', profile: 'fixture',
    ...(action === 'pair' ? { address, code } : {}), ...(action === 'export' ? { asset } : {}), ...(action === 'pause' ? { scope } : {}) })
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
  // Exercise a second window without bursting through the first window's ten-call limit.
  caller.id = 4
  const paired = await invoke('pair', randomUUID())
  assert.deepEqual(unexpected, [])
  assert.equal(paired.kind, 'devices', JSON.stringify(paired))
  const saved = paired.devices[0].ticket
  const opened = await invoke('open', saved)
  assert.deepEqual(unexpected, [])
  assert.equal(opened.kind, 'connected', JSON.stringify(opened))
  assert.equal((await invoke('frame', saved)).image, 'data:image/png;base64,' + image)
  const transfer = await invoke('export', saved)
  assert.deepEqual(unexpected, [])
  assert.equal(transfer.status, 'saved', JSON.stringify(transfer))
  assert.equal(writes, 1)
  assert.equal(received.toString('base64'), image)
  console.log('Image export: binary stdin, one write and independent digest readback passed')
  assert.equal((await invoke('pause', saved)).phone.control, 'held')
  assert.equal((await invoke('close', saved)).kind, 'closed')
  caller.id = 5
  connected = true
  const cable = (await invoke('list')).devices[0].ticket
  assert.equal((await invoke('open', cable)).phone.control, 'held')
  assert.equal((await invoke('resume', cable)).kind, 'closed')
  assert.equal(hold, null)
  assert.equal((await invoke('frame', cable)).kind, 'error')
  console.log('Manual control: wireless pause, USB reconnect, revalidation and ticket retirement passed')
  const bound = await invoke('wifi')
  const removed = await invoke('forget', bound.devices[0].ticket)
  assert.deepEqual(removed.devices, [])
  assert.ok(removed.cleanup.at > 0)
  assert.deepEqual(removed.cleanup, { at: removed.cleanup.at, copies: 1, teaching: false, pending: false, held: false })
  const reopened = androidBindings(() => path.join(temp, 'devices.json'))
  assert.deepEqual(reopened.lastCleanup('fixture'), removed.cleanup)
  assert.equal(reopened.lastCleanup('another'), undefined)
  assert.deepEqual(reopened.history('fixture', undefined, asset), [])
  assert.equal(writes, 1)
  assert.equal(captures, 2)
  console.log('Wireless fixture: pairing, TLS, identity, frame, unbind and isolated cleanup receipt passed')
} finally {
  server.close()
  await rm(temp, { recursive: true, force: true })
}
