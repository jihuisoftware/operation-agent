import { execFile } from 'node:child_process'
import { access, constants } from 'node:fs/promises'
import { homedir } from 'node:os'
import path from 'node:path'

import { draftChannel } from './android-draft'
import { phoneFiles } from './android-export'
import { phoneLessonReader } from './android-lesson-adb'
import { UsbError } from './android-usb-types'
import { type LocalNetwork, wifiAdb } from './android-wifi'

export interface UsbTransport {
  wifi?: string
  endpoint?: string
  serial: string
  transport: string
  port: string
  model: string
  state: 'device' | 'offline' | 'unauthorized'
}

export type Run = (args: string[], signal: AbortSignal, maxBytes: number, secret?: Buffer) => Promise<Buffer>

async function executable() {
  const home = homedir()

  const sdk = process.platform === 'darwin' ? path.join(home, 'Library', 'Android', 'sdk')
    : process.platform === 'win32' ? path.join(home, 'AppData', 'Local', 'Android', 'Sdk')
      : path.join(home, 'Android', 'Sdk')

  const name = process.platform === 'win32' ? 'adb.exe' : 'adb'

  for (const root of [sdk, process.env.ANDROID_HOME, process.env.ANDROID_SDK_ROOT]) {
    if (!root || !path.isAbsolute(root)) { continue }
    const file = path.join(root, 'platform-tools', name)

    if (await access(file, constants.X_OK).then(() => true, () => false)) { return file }
  }

  throw new UsbError('找不到本机 Android SDK 的平台工具，请安装 Platform-Tools 并重新打开应用。')
}

const runAdb: Run = async (args, signal, maxBytes, secret) => {
  const file = await executable()
  const env: NodeJS.ProcessEnv = { ADB_MDNS_AUTO_CONNECT: '0' }

  for (const key of ['HOME', 'USERPROFILE', 'SystemRoot', 'LOCALAPPDATA', 'TEMP', 'TMP', 'TMPDIR']) {
    if (process.env[key]) { env[key] = process.env[key] }
  }

  return new Promise<Buffer>((resolve, reject) => {
    const child = execFile(file, args, { encoding: 'buffer', windowsHide: true, env, signal, timeout: 6000, maxBuffer: maxBytes },
      (error, stdout) => {
        if (error) { reject(new UsbError('无法读取本机 USB 设备，请核对调试授权和数据线后重试。')) }
        else { resolve(stdout) }
      })

    if (secret) {
      child.stdin?.on('error', () => reject(new UsbError('数据未能送达本机 ADB。')))
      child.stdin?.end(secret)
    }
  })
}

function parseDevice(line: string): UsbTransport | null {
  const [serial, state, ...fields] = line.trim().split(/\s+/)

  if (!/^[a-zA-Z0-9_.-]{1,128}$/.test(serial) || /^(?:emulator-|adb-.*\._adb-)/.test(serial)) { return null }

  if (state !== 'device' && state !== 'offline' && state !== 'unauthorized') { return null }
  const field = (name: string) => fields.find(item => item.startsWith(name + ':'))?.slice(name.length + 1) || ''
  const transport = field('transport_id')
  const model = field('model')

  if (!/^[1-9]\d{0,14}$/.test(transport)) { return null }

  return { serial, transport, state, port: field('usb'),
    model: model !== serial && /^[\w.-]{1,60}$/.test(model) ? model.replaceAll('_', ' ') : 'Android 手机' }
}

export function sameTransport(a: UsbTransport, b: UsbTransport) {
  return a.serial === b.serial && a.transport === b.transport && a.port === b.port && b.state === 'device'
}

function requireUnlocked(power: string, policy: string) {
  const awake = /^\s*mWakefulness=Awake\s*$/m.test(power)
  const unlocked = /^\s*KeyguardServiceDelegate\s+showing=false\s+(?:showingAndNotOccluded=false\s+)?inputRestricted=false\b/m.test(policy)
  const restricted = /^\s*(?:showing|showingAndNotOccluded|inputRestricted|dreaming)=true\b/m.test(policy)

  if (!awake || !unlocked || restricted) {
    throw new UsbError('手机可能已锁屏或无法确认解锁状态。请解锁后再试。')
  }
}

function foreground(windows: string) {
  // screencap returns the default display. Never infer it from an external
  // display's foreground window or a partial multi-display dump.
  if (windows.match(/^\s*mCurrentFocus=/gm)?.length !== 1 ||
    windows.match(/^\s*mFocusedApp=/gm)?.length !== 1 ||
    /^\s*mTopFocusedDisplayId=(?!0\s*$)/m.test(windows)) {
    throw new UsbError('无法确认手机主屏幕，请断开扩展显示后重试。')
  }

  const focus = [...windows.matchAll(/^\s*mCurrentFocus=Window\{([a-f\d]+) u0 ([a-zA-Z][\w.]{1,150})\/[\w.$]+\}/gm)]
  const app = [...windows.matchAll(/^\s*mFocusedApp=ActivityRecord\{[a-f\d]+ u0 ([a-zA-Z][\w.]{1,150})\//gm)]

  if (focus.length !== 1 || app.length !== 1 || app[0][1] !== focus[0][2] || !focus[0][2].includes('.') ||
      /^(?:com\.android\.|com\.google\.android\.(?:permissioncontroller|packageinstaller)|android\.)/.test(focus[0][2])) {
    throw new UsbError('请切换到普通应用，关闭系统弹窗后再查看。')
  }

  return { windowId: focus[0][1], packageName: focus[0][2] }
}

function validateFrame(data: Buffer) {
  if (data.length < 45 || data.length > 12 * 1024 * 1024 ||
      data.subarray(0, 16).toString('hex') !== '89504e470d0a1a0a0000000d49484452' ||
      data.subarray(-8).toString('hex') !== '49454e44ae426082') {
    throw new UsbError('未取得完整的手机画面。')
  }

  const width = data.readUInt32BE(16)
  const height = data.readUInt32BE(20)

  if (!width || !height || width > 8192 || height > 8192 || width * height > 16_000_000) {
    throw new UsbError('手机画面尺寸不受支持。')
  }
}

export function usbAdb(run: Run = runAdb, networks?: () => LocalNetwork[]) {
  const wifi = wifiAdb(run, networks)

  async function text(args: string[], signal: AbortSignal, max = 128 * 1024) {
    signal.throwIfAborted()
    const bytes = await run(args, signal, max)

    return bytes.toString('utf8').trim()
  }

  async function devices(signal: AbortSignal) {
    const listing = await text(['devices', '-l'], signal)
    const rows = listing.split(/\r?\n/).map(parseDevice).filter((item): item is UsbTransport => item !== null)
    const choices = rows.filter(item => item.port)

    // libusb can omit usb: entirely. -d selects only a single USB transport
    // and fails if there are multiple. Never infer USB from a serial alone.
    if (!choices.length && rows.length) {
      const selected = await text(['-d', 'get-serialno'], signal).catch(() => '')
      signal.throwIfAborted()
      choices.push(...rows.filter(item => item.serial === selected))
    }

    return choices.filter(item => rows.every(other => other === item ||
      (other.serial !== item.serial && other.transport !== item.transport)))
  }

  async function validate(device: UsbTransport, signal: AbortSignal) {
    if (device.wifi) { return wifi.validate(device, signal) }

    if (!(await devices(signal)).some(item => sameTransport(device, item))) {
      throw new UsbError('手机已断开、重新连接或授权失效，请重新选择。')
    }
  }

  async function screen(device: UsbTransport, signal: AbortSignal) {
    await validate(device, signal)
    const cmd = ['-t', device.transport, 'exec-out', 'dumpsys']
    const power = await text([...cmd, 'power'], signal, 1024 * 1024)
    const policy = await text([...cmd, 'window', 'policy'], signal, 1024 * 1024)
    requireUnlocked(power, policy)
    const windows = await text([...cmd, 'window', 'displays'], signal, 4 * 1024 * 1024)

    return foreground(windows)
  }

  return {
    devices,
    validate,
    screen,
    files: phoneFiles(run),
    drafts: draftChannel(run),
    lessons: phoneLessonReader(run),
    wifi,
    async inspect(device: UsbTransport, signal: AbortSignal) {
      await validate(device, signal)

      if (!device.wifi) {
        const serial = await text(['-t', device.transport, 'exec-out', 'getprop', 'ro.serialno'], signal, 256)

        if (serial !== device.serial || /^(?:unknown|null|0+)$/i.test(serial)) {
          throw new UsbError('USB 设备标识与手机不一致，请核对数据线和授权。')
        }
      }

      const level = await text(['-t', device.transport, 'exec-out', 'getprop', 'ro.build.version.sdk'], signal, 128)

      if (!/^[1-9]\d{0,2}$/.test(level)) { throw new UsbError('无法确认 Android 系统版本。') }
      await validate(device, signal)

      if (device.wifi && Number(level) < 30) { throw new UsbError('无线调试要求 Android 11 或更高版本。') }

      return Number(level)
    },
    async preview(device: UsbTransport, signal: AbortSignal, confirm: (app: string) => Promise<boolean>) {
      const initial = await screen(device, signal)

      if (!await confirm(initial.packageName)) { return null }

      const check = async () => {
        const live = await screen(device, signal)

        if (live.packageName !== initial.packageName || live.windowId !== initial.windowId) {
          throw new UsbError('手机前台窗口已变化，已丢弃画面。')
        }
      }

      await check()
      signal.throwIfAborted()
      const data = await run(['-t', device.transport, 'exec-out', 'screencap', '-p'], signal, 12 * 1024 * 1024)

      try {
        validateFrame(data)
        await check()
        signal.throwIfAborted()

        return { packageName: initial.packageName, image: 'data:image/png;base64,' + data.toString('base64') }
      } finally { data.fill(0) }
    }
  }
}
