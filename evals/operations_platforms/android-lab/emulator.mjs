import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import { createHash } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import { build } from 'esbuild'

const run = promisify(execFile)
export async function desktopBridge() {
  const root = fileURLToPath(new URL('../../../', import.meta.url))
  const bundle = await build({
    stdin: { contents: "export * from './android-bindings'; export * from './android-usb-adb'; export * from './android-usb-session'",
      resolveDir: path.join(root, 'apps/desktop/electron') },
    bundle: true, format: 'esm', platform: 'node', target: 'node22', write: false
  })
  return import('data:text/javascript;base64,' + Buffer.from(bundle.outputFiles[0].contents).toString('base64'))
}

export async function emulator(sdk, localApk, active, temp, loseReceipt = false, peer = false, consoleHome = null) {
  assert.ok(['org.operations.lessonlab', 'org.operations.inbox'].includes(active))
  const target = peer ? 'emulator-5678' : 'emulator-5676'
  let trials = 0
  const sha = createHash('sha256').update(await readFile(localApk)).digest('hex')
  const adb = async (...args) => (await run(sdk, ['-P', '17431', '-s', target, ...args], {
    ...(consoleHome && args[0] === 'emu' ? { env: { ...process.env, HOME: consoleHome } } : {}),
    timeout: 10000, maxBuffer: 4 * 1024 * 1024
  })).stdout.trim()
  assert.equal((await adb('emu', 'avd', 'name')).split(/\r?\n/)[0], peer ? 'OPLessonPeer' : 'OPLessonATD')
  assert.equal(await adb('shell', 'getprop', 'ro.kernel.qemu'), '1')
  assert.equal(await adb('shell', 'getprop', 'sys.boot_completed'), '1')
  const serial = await adb('shell', 'getprop', 'ro.serialno')
  const apk = (await adb('exec-out', 'pm', 'path', active)).match(/^package:(\/data\/app\/[\w~=./-]+\/base\.apk)$/)
  assert.ok(apk)
  assert.equal((await adb('exec-out', 'sha256sum', apk[1])).split(/\s+/)[0], sha)
  const { createUsbSession, usbAdb, androidBindings, usbRequest } = await desktopBridge()
  const clicks = new Map()
  const focus = async () => {
    const info = await adb('exec-out', 'dumpsys', 'window', 'displays')
    assert.ok(info.split('\n').some(line => line.includes('mCurrentFocus=Window{') && line.includes(' u0 ' + active + '/')))
  }
  async function controls() {
    await focus()
    await adb('exec-out', 'uiautomator', 'dump', '/data/local/tmp/lesson.xml')
    const view = await adb('exec-out', 'cat', '/data/local/tmp/lesson.xml')
    clicks.clear()
    const nodes = view.match(/<node [^>]*>/g) || []
    for (const node of nodes) {
      if (!node.includes('package="' + active + '"')) continue
      const label = node.match(/ content-desc="([^"]+)"/)?.[1] || node.match(/ text="([^"]+)"/)?.[1]
      const rect = node.match(/bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"/)?.slice(1).map(Number)
      if (rect && rect[2] > rect[0] && rect[3] > rect[1]) {
        clicks.set(label, [String((rect[0] + rect[2]) >> 1), String((rect[1] + rect[3]) >> 1)])
      }
    }
    return view
  }
  async function tap(...labels) {
    for (const label of labels) {
      await focus()
      assert.ok(clicks.has(label), 'Missing button ' + label + ' in ' + [...clicks.keys()])
      await adb('shell', 'input', 'tap', ...clicks.get(label))
    }
  }
  const runner = async (args, signal, maxBuffer, input) => {
    // Only the USB enumeration is synthesized. Production intentionally excludes emulators.
    if (args.join(' ') === 'devices -l') return Buffer.from(serial + ' device usb:1 transport_id:7')
    if (input) {
      assert.equal(active, 'org.operations.inbox')
      assert.deepEqual(args.slice(0, -1), ['-t', '7', 'shell', '-T', 'content', 'write', '--user', '0', '--uri'])
      assert.match(args.at(-1), /^content:\/\/org\.operations\.inbox\.reference\/(?:draft|trial|reply)\/[0-9a-f-]{36}$/)
      const task = run(sdk, ['-P', '17431', '-s', target, ...args.slice(2)], {
        signal, timeout: 6000, maxBuffer, encoding: 'buffer'
      })
      task.child.stdin.on('error', () => task.child.kill())
      task.child.stdin.end(input)
      return (await task).stdout
    }
    assert.deepEqual(args.slice(0, 3), ['-t', '7', 'exec-out'])
    if (args[3] === 'content' && args[4] === 'call') {
      assert.equal(active, 'org.operations.lessonlab')
      trials++
    }
    const out = (await run(sdk, ['-P', '17431', '-s', target, ...args.slice(2)], {
      signal, timeout: 6000, maxBuffer, encoding: 'buffer'
    })).stdout
    if (args[3] === 'content' && args[4] === 'call' &&
        (loseReceipt === true || (loseReceipt === 'saveCard' && args.includes('saveCard')))) {
      throw new Error('Injected response loss')
    }
    return out
  }
  const session = createUsbSession(usbAdb(runner), Date.now, androidBindings(() => path.join(temp, 'phones.json')))
  return { session, usbRequest, sha, adb, controls, tap, focus, serial, runner, trialCount: () => trials }
}

export async function dualSession(first, peer, temp) {
  assert.ok(first.serial && peer.serial && first.serial !== peer.serial, 'The two test devices need distinct boot serials')
  const { createUsbSession, usbAdb, androidBindings } = await desktopBridge()
  const runner = async (args, signal, maxBuffer, input) => {
    if (args.join(' ') === 'devices -l') {
      return Buffer.from(first.serial + ' device usb:1 transport_id:7\n' + peer.serial + ' device usb:2 transport_id:8')
    }
    assert.equal(args[0], '-t')
    assert.ok(['7', '8'].includes(args[1]))
    const phone = args[1] === '7' ? first : peer
    return phone.runner(['-t', '7', ...args.slice(2)], signal, maxBuffer, input)
  }
  return createUsbSession(usbAdb(runner), Date.now, androidBindings(() => path.join(temp, 'dual-phones.json')))
}
