/** Exercise a real asset library with a temporary shell or the dedicated lesson AVD.
 * Enumeration and mDNS are local fixtures. Never scan, pair or contact a network peer. */
import assert from 'node:assert/strict'
import { execFile, spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdir, mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import { desktopBridge, emulator } from './emulator.mjs'

const exec = promisify(execFile)
const root = fileURLToPath(new URL('../../../', import.meta.url))
const [sdk, localApk] = process.argv.slice(2)
assert.equal(!!sdk, !!localApk)
const temp = await mkdtemp(path.join(tmpdir(), 'operations-copy-'))
const registryFile = path.join(temp, 'phones.json')
const { createUsbSession, usbAdb, androidBindings, usbRequest } = await desktopBridge()
const python = spawn(process.env.HERMES_PYTHON, ['-u', '-c', [
  'import io, json, sys',
  'from PIL import Image',
  'from fastapi import FastAPI, Depends',
  'from starlette.testclient import TestClient',
  'from plugins.operations.dashboard import asset_api, library_api, workspace_api',
  'from plugins.operations.workspaces import Workspaces',
  'from plugins.operations.service import revoke_asset',
  'app=FastAPI()',
  'for module in (asset_api,library_api,workspace_api):',
  '    app.include_router(module.router,prefix="/api/plugins/operations",dependencies=[Depends(workspace_api.scope_dependency)])',
  'store=Workspaces().store()',
  'buf=io.BytesIO()',
  'Image.new("RGB",(72,64),"teal").save(buf,format="PNG")',
  'digest=store.add_asset("本地练习.png",buf.getvalue(),True)',
  'print(json.dumps(dict(business=store.scope["business_id"],topic=store.scope["id"],digest=digest,covers=False)))',
  'with TestClient(app) as client:',
  '    for line in sys.stdin:',
  '        url=json.loads(line)',
  '        if url=="revoke":',
  '            revoke_asset(store,digest)',
  '            print("true")',
  '        else:',
  '            response=client.get(url)',
  '            assert response.status_code==200, response.status_code',
  '            print(json.dumps(response.json()))'
].join('\n')], { cwd: root, env: { PATH: process.env.PATH, HOME: temp, HERMES_HOME: temp, HERMES_RUNTIME_DIR: temp, PYTHONDONTWRITEBYTECODE: '1' },
  stdio: ['pipe', 'pipe', 'inherit'] })
const lines = createInterface({ input: python.stdout })[Symbol.asyncIterator]()
const receive = async () => JSON.parse((await lines.next()).value)
const api = async name => {
  python.stdin.write(JSON.stringify(name) + '\n')
  return receive()
}
try {
  const asset = await receive()
  const active = 'org.operations.lessonlab'
  const avd = sdk && await emulator(sdk, localApk, active, temp)
  if (avd) {
    await avd.adb('shell', 'am', 'start', '-W', '-S', '-n', active + '/.LessonActivity')
    await avd.focus()
  } else {
    await mkdir(path.join(temp, 'Download'))
  }
  const serial = avd ? avd.serial : 'FixturePhone71'
  const profile = 'lab'
  const guid = 'adb-' + serial + '-Test01'
  const fixture = androidBindings(() => registryFile)
  fixture.bind(profile, serial, guid, fixture.revision())
  const networks = () => [{ address: '192.168.42.9', netmask: '255.255.255.0' }]
  let writes = 0
  let probes = 0
  let savedPath
  let wifi = false
  const run = async (args, signal, maxBuffer, bytes) => {
    if (args.join(' ') === 'devices -l') {
      return Buffer.from(wifi ? guid + '._adb-tls-connect._tcp device transport_id:9' : serial + ' device usb:1 transport_id:7')
    }
    if (args.join(' ') === 'mdns services') return Buffer.from(guid + ' _adb-tls-connect._tcp 192.168.42.11:39111')
    assert.deepEqual(args.slice(0, 2), ['-t', wifi ? '9' : '7'])
    assert.ok(bytes ? args[2] === 'shell' && args[3] === '-T' : args[2] === 'exec-out')
    const command = args.at(-1)
    const fileOperation = command.startsWith('cd /sdcard/Download && ')
    if (bytes) {
      assert.ok(fileOperation)
      assert.equal(createHash('sha256').update(bytes).digest('hex'), asset.digest)
      writes++
    } else if (fileOperation) probes++
    if (!avd && !fileOperation) {
      const reply = {
        'getprop ro.serialno': serial,
        'getprop ro.build.version.sdk': '30',
        'dumpsys power': 'mWakefulness=Awake',
        'dumpsys window policy': 'KeyguardServiceDelegate\n showing=false\n inputRestricted=false',
        'dumpsys window displays': 'mCurrentFocus=Window{af u0 org.demo/.A}\nmFocusedApp=ActivityRecord{aa u0 org.demo/.A t1}'
      }[args.slice(3).join(' ')]
      assert.ok(reply)
      return Buffer.from(reply)
    }
    if (avd && fileOperation) await avd.focus()
    const task = exec(avd ? sdk : '/bin/sh', avd
      ? ['-P', '17431', '-s', 'emulator-5676', ...args.slice(2)]
      : ['-c', command.replace('/sdcard/Download', 'Download')],
    { cwd: temp, maxBuffer, signal, timeout: 6000, encoding: 'buffer' })
    task.child.stdin.end(bytes)
    const output = (await task).stdout
    if (bytes) {
      assert.equal(output.toString().trim(), 'saved')
      throw new Error('Injected cable disconnect after the file was saved')
    }
    return output
  }
  const approvals = []
  const caller = {
    id: 1, current: () => true, confirm: async () => true, authorize: async () => true,
    dispatch: async (req, connection) => {
      assert.equal(connection, 'local')
      assert.equal(req.profile, profile)
      assert.equal(req.method, 'GET')
      assert.ok(!req.path.includes(serial))
      return api(req.path)
    },
    confirmExport: async info => {
      approvals.push(info.existing)
      assert.match(info.location, /^Download\/Operations-[a-f0-9-]{36}\/image\.png$/)
      if (savedPath) assert.equal(info.location, savedPath)
      savedPath = info.location
      return true
    }
  }
  const connect = async () => {
    const manager = createUsbSession(usbAdb(run, networks), Date.now, androidBindings(() => registryFile))
    const invoke = async (action, ticket) => {
      const request = usbRequest({ action, connectionId: 'local', profile, ...(ticket ? { ticket } : {}),
        ...(['copies', 'export'].includes(action) ? { asset } : {}) })
      assert.ok(request)
      return manager.invoke(caller, request)
    }
    const list = await invoke(wifi ? 'wifi' : 'list')
    assert.equal(list.kind, 'devices', list.message)
    const ticket = list.devices[0].ticket
    const connected = await invoke('open', ticket)
    assert.equal(connected.kind, 'connected', connected.message)
    return { phone: connected.phone, request: action => invoke(action, ticket) }
  }
  const usb = await connect()
  assert.deepEqual((await usb.request('copies')).copies, [])
  const lost = await usb.request('export')
  assert.equal(lost.kind, 'error')
  assert.equal(writes, 1, lost.message)
  assert.ok(savedPath)
  const bytes = avd ? await avd.adb('exec-out', 'sha256sum', '/sdcard/' + savedPath)
    : createHash('sha256').update(await readFile(path.join(temp, savedPath))).digest('hex')
  assert.equal(bytes.split(' ')[0], asset.digest)
  wifi = true
  const wireless = await connect()
  assert.equal(wireless.phone.label, usb.phone.label)
  assert.equal(wireless.phone.pending, savedPath)
  const verified = await wireless.request('verify')
  assert.equal(verified.status, 'saved', verified.message)
  assert.equal((await wireless.request('copies')).copies[0].channel, 'wifi')
  const reuse = await wireless.request('export')
  assert.equal(reuse.status, 'reused', reuse.message)
  assert.deepEqual(approvals, [false, true])
  assert.equal(writes, 1)
  assert.equal(probes, 2)
  assert.equal(await api('revoke'), true)
  assert.equal((await wireless.request('export')).kind, 'error')
  assert.equal(writes, 1)
  assert.equal(probes, 2)
  const disk = await readFile(registryFile, 'utf8')
  assert.ok(!disk.includes(serial) && !disk.includes(asset.digest))
  console.log(avd ? 'Android 11 AVD' : 'Local shell', 'one image saved, 2 probes, one device after simulated transport change, revoked asset blocked')
} finally {
  python.stdin.end()
  if (python.exitCode === null) await new Promise(resolve => python.once('exit', resolve))
  await rm(temp, { recursive: true, force: true })
}
