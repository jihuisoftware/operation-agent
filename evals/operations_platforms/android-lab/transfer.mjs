/** Exercise a real asset library with a temporary shell or the dedicated lesson AVD.
 * Enumeration and mDNS are local fixtures. Never scan, pair or contact a network peer. */
import assert from 'node:assert/strict'
import { execFile, spawn } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdir, mkdtemp, readFile, rename, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import { desktopBridge, emulator } from './emulator.mjs'

const exec = promisify(execFile)
const root = fileURLToPath(new URL('../../../', import.meta.url))
const interrupted = process.argv.includes('--interrupted')
const [sdk, localApk] = process.argv.slice(2).filter(arg => arg !== '--interrupted')
assert.equal(!!sdk, !!localApk)
const temp = await mkdtemp(path.join(tmpdir(), 'operations-copy-'))
const registryFile = path.join(temp, 'phones.json')
const { createUsbSession, usbAdb, androidBindings, usbRequest } = await desktopBridge()
const python = spawn(process.env.HERMES_PYTHON, ['-u', '-c', [
  'import io, json, sys, uuid',
  'from PIL import Image',
  'from fastapi import FastAPI, Depends',
  'from starlette.testclient import TestClient',
  'from plugins.operations.dashboard import asset_api, library_api, workspace_api',
  'from plugins.operations.workspaces import Workspaces',
  'from plugins.operations.workspace_execution import link_account',
  'from plugins.operations.service import revoke_asset',
  'app=FastAPI()',
  'for module in (asset_api,library_api,workspace_api):',
  '    app.include_router(module.router,prefix="/api/plugins/operations",dependencies=[Depends(workspace_api.scope_dependency)])',
  'store=Workspaces().store()',
  'directory=store.workspace',
  'scope=dict(business_id=store.scope["business_id"],topic_id=store.scope["id"])',
  'buf=io.BytesIO()',
  'Image.new("RGB",(72,64),"teal").save(buf,format="PNG")',
  'digest=store.add_asset("本地练习.png",buf.getvalue(),True)',
  'print(json.dumps(dict(business=store.scope["business_id"],topic=store.scope["id"],digest=digest,covers=False)))',
  'with TestClient(app) as client:',
  '    for line in sys.stdin:',
  '        url=json.loads(line)',
  '        if url=="rebind":',
  '            alternate=uuid.uuid4().hex',
  '            with directory.connection() as db:',
  '                db.execute("INSERT INTO accounts(id) VALUES (?)",(alternate,))',
  '            for account in (alternate,store.scope["account"]):',
  '                link_account(directory,scope["business_id"],account)',
  '            print("true")',
  '        elif url=="reselect":',
  '            peer=directory.create("另一个主题",business=scope["business_id"])',
  '            for selected in (peer,scope):',
  '                client.put("/api/plugins/operations/workspaces/selection",json=selected).raise_for_status()',
  '            print("true")',
  '        elif url=="revoke":',
  '            revoke_asset(store,digest)',
  '            print("true")',
  '        else:',
  '            response=client.get(url)',
  '            print(json.dumps([response.status_code,response.json()]))'
].join('\n')], { cwd: root, env: { PATH: process.env.PATH, HOME: temp, HERMES_HOME: temp, HERMES_RUNTIME_DIR: temp, PYTHONDONTWRITEBYTECODE: '1' },
  stdio: ['pipe', 'pipe', 'inherit'] })
const closed = new Promise(resolve => python.once('close', resolve))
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
  const started = Promise.withResolvers()
  const resume = Promise.withResolvers()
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
      if (interrupted) {
        started.resolve()
        await resume.promise
        assert.ok(signal.aborted)
        throw new Error('Synthetic loss before creating the target directory')
      }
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
  let change
  let revoked = false
  let denied = 0
  const caller = {
    id: 1, current: () => true, confirm: async () => true, authorize: async () => true,
    dispatch: async (req, connection) => {
      assert.equal(connection, 'local')
      assert.equal(req.profile, profile)
      assert.equal(req.method, 'GET')
      assert.ok(!req.path.includes(serial))
      const [status, value] = await api(req.path)
      if (status !== 200) {
        assert.equal(status, 400)
        assert.ok(revoked && req.path.includes('phone_export=true'))
        denied++
        throw new Error('Revoked fixture asset')
      }
      return value
    },
    confirmExport: async info => {
      assert.match(info.location, /^Download\/Operations-[a-f0-9-]{36}\/image\.png$/)
      if (change) {
        assert.equal(info.existing, false)
        assert.equal(await api(change), true)
        change = undefined
        return true
      }
      approvals.push(info.existing)
      if (savedPath) assert.equal(info.location, savedPath)
      savedPath = info.location
      return true
    }
  }
  const newManager = () => createUsbSession(usbAdb(run, networks), Date.now, androidBindings(() => registryFile))
  const connect = async (manager = newManager(), window = caller) => {
    const invoke = async (action, ticket) => {
      const request = usbRequest({ action, connectionId: 'local', profile, ...(ticket ? { ticket } : {}),
        ...(['copies', 'export'].includes(action) ? { asset } : {}) })
      assert.ok(request)
      return manager.invoke(window, request)
    }
    const list = await invoke(wifi ? 'wifi' : 'list')
    assert.equal(list.kind, 'devices', list.message)
    const ticket = list.devices[0].ticket
    const connected = await invoke('open', ticket)
    assert.equal(connected.kind, 'connected', connected.message)
    return { phone: connected.phone, request: action => invoke(action, ticket) }
  }
  for (const operation of ['rebind', 'reselect']) {
    const initial = await connect()
    change = operation
    const result = await initial.request('export')
    assert.equal(change, undefined)
    assert.equal(result.kind, 'error')
    assert.match(result.message, /图片授权/)
    assert.equal(writes, 0)
    assert.equal(probes, 0)
    assert.equal(androidBindings(() => registryFile).pendingCopy(profile, serial), undefined)
  }
  console.log('Account and topic round trips during separate approvals: zero writes, probes or pending copies')
  if (interrupted) {
    const manager = newManager()
    const usb = await connect(manager)
    const delayed = usb.request('export')
    await Promise.race([started.promise, delayed.then(reply => assert.fail('write not started: ' + reply.kind))])
    assert.equal((await usb.request('close')).kind, 'closed')
    wifi = true
    const wireless = await connect(manager, { ...caller, id: 2 })
    assert.equal(wireless.phone.pending, savedPath)
    const verify = async status => {
      const result = await wireless.request('verify')
      assert.equal(result.status, status, result.message)
      assert.equal(result.location, savedPath)
      assert.equal(result.phone.pending, status === 'missing' ? undefined : savedPath)
      const ledger = androidBindings(() => registryFile)
      const history = ledger.history(profile, serial, asset)
      assert.equal(history.length, 1)
      assert.equal(history[0].status, status === 'missing' ? 'missing' : 'pending')
      assert.equal(history[0].channel, status === 'writing' ? 'usb' : 'wifi')
      assert.equal(history[0].issue, ['partial', 'incomplete', 'changed'].includes(status) ? status : undefined)
      assert.deepEqual(ledger.history('other-profile', serial, asset), [])
      assert.ok(!JSON.stringify(history).includes(savedPath))
    }
    try {
      await verify('writing')
    } finally {
      resume.resolve()
    }
    assert.equal((await delayed).kind, 'error')
    await stageInterruptedFiles(avd, savedPath, verify)
    assert.equal(writes, 1)
    assert.equal(probes, 5)
    assert.deepEqual(approvals, [false])
    assert.equal((await wireless.request('copies')).copies[0].status, 'missing')
    assert.equal(androidBindings(() => registryFile).pendingCopy(profile, serial), undefined)
    console.log(avd ? 'Android 11 AVD' : 'Local shell', '1 interrupted write, 5 read-only probes, no resend')
  } else {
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
    revoked = true
    assert.equal((await wireless.request('export')).kind, 'error')
    assert.equal(denied, 1)
    assert.equal(writes, 1)
    assert.equal(probes, 2)
    const disk = await readFile(registryFile, 'utf8')
    assert.ok(!disk.includes(serial) && !disk.includes(asset.digest))
    console.log(avd ? 'Android 11 AVD' : 'Local shell', 'one image saved, 2 probes, one device after simulated transport change, revoked asset blocked')
  }
} finally {
  python.stdin.end()
  const code = await closed
  await rm(temp, { recursive: true, force: true })
  assert.equal(code, 0, 'Private asset service exited abnormally')
}

async function stageInterruptedFiles(avd, savedPath, verify) {
  // Only stage synthetic files under the freshly approved UUID. The production
  // probes must leave them intact for the next step, even on a digest mismatch.
  assert.match(savedPath, /^Download\/Operations-[a-f0-9-]{36}\/image\.png$/)
  const image = path.join(avd ? '/sdcard' : temp, savedPath)
  const dir = path.dirname(image)
  const part = path.join(dir, '.part')
  const move = (from, to) => avd ? avd.adb('shell', 'mv', '-n', from, to) : rename(from, to)
  if (avd) await avd.adb('shell', 'mkdir', dir)
  else await mkdir(dir)
  await verify('incomplete')
  if (avd) await avd.adb('shell', 'touch', part)
  else await writeFile(part, '', { flag: 'wx' })
  await verify('partial')
  await move(part, image)
  await verify('changed')
  await move(dir, dir + '-moved')
  await verify('missing')
  const moved = path.join(dir + '-moved', 'image.png')
  if (avd) await avd.adb('shell', 'test', '-f', moved)
  else assert.equal((await readFile(moved)).length, 0)
}
