import { createHash, randomUUID } from 'node:crypto'
import { existsSync, readFileSync, renameSync, statSync, unlinkSync, writeFileSync } from 'node:fs'

import { UsbError } from './android-usb-types'

export interface PhoneBinding {
  id: string
  owner: string
  hardware: string
  wireless: string
  generation: string
}

export interface PhoneCopy {
  id: string
  digest: string
  suffix: string
}

interface Control {
  id: string
  owner: string
  hardware: string
}

interface Pending extends PhoneCopy, Control {}

interface Directory {
  salt: string
  revision: string
  devices: PhoneBinding[]
  pending?: Pending[]
  controls?: Control[]
  lessons?: Control[]
}

function digest(salt: string, key: string) {
  return createHash('sha256').update(salt).update(key).digest('hex')
}

const token = /^[a-f0-9-]{36}$/
const hash = /^[a-f0-9]{64}$/

function valid(row: PhoneBinding) {
  return token.test(row.id) && token.test(row.generation) && hash.test(row.owner) &&
    hash.test(row.hardware) && hash.test(row.wireless)
}

function validPending(row: Pending) {
  return typeof row.id === 'string' && token.test(row.id) && typeof row.digest === 'string' && hash.test(row.digest) &&
    ['png', 'jpg', 'jpeg', 'webp'].includes(row.suffix) && hash.test(row.owner) && hash.test(row.hardware)
}

function validControls(rows: Control[], perProfile = false) {
  return Array.isArray(rows) && rows.every(row => typeof row.id === 'string' && token.test(row.id) &&
    hash.test(row.hardware) && hash.test(row.owner)) &&
    new Set(rows.map(row => perProfile ? row.owner + row.hardware : row.hardware)).size === rows.length
}

/** Single Electron host. No plaintext platform IDs, IP addresses or pairing secrets on disk. */
export function androidBindings(file: () => string) {
  let directory: Directory | undefined
  let retirementFailed = false

  function read(): Directory {
    if (retirementFailed) { throw new UsbError('本机设备登记未能清理，已停止连接。请检查本机数据。') }

    if (directory) { return directory }
    const path = file()

    if (!existsSync(path)) {
      directory = { salt: randomUUID(), revision: randomUUID(), devices: [] }

      return directory
    }

    try {
      if (statSync(path).size > 1024 * 1024) { throw new Error() }
      const parsed: Directory = JSON.parse(readFileSync(path, 'utf8'))

      if (!token.test(parsed.salt) || !token.test(parsed.revision) || !Array.isArray(parsed.devices) ||
        (parsed.controls !== undefined && !validControls(parsed.controls)) ||
        (parsed.lessons !== undefined && !validControls(parsed.lessons, true)) ||
        !parsed.devices.every(valid) || (parsed.pending !== undefined &&
          (!Array.isArray(parsed.pending) || !parsed.pending.every(validPending)))) { throw new Error() }

      directory = parsed

      return parsed
    } catch {
      throw new UsbError('本机设备登记无法读取，已停止连接。请先检查本机数据。')
    }
  }

  function save(devices: PhoneBinding[], pending = read().pending, controls = read().controls, lessons = read().lessons) {
    const next = { ...read(), devices, pending, controls, lessons, revision: randomUUID() }
    const path = file()
    const temp = path + '.' + next.revision + '.tmp'

    try {
      writeFileSync(temp, JSON.stringify(next), { flag: 'wx', mode: 0o600 })
      renameSync(temp, path)
      directory = next
    } catch {
      if (existsSync(temp)) { unlinkSync(temp) }
      throw new UsbError('无法保存本机设备登记，请检查存储权限。')
    }
  }

  const hardware = (serial: string) => digest(read().salt, 'serial:' + serial)
  const owner = (profile: string) => digest(read().salt, 'profile:' + profile)
  const wireless = (guid: string) => digest(read().salt, 'guid:' + guid)
  const find = (serial: string) => read().devices.find(row => row.hardware === hardware(serial))
  const manual = (serial: string) => read().controls?.find(row => row.hardware === hardware(serial))

  const pendingCopy = (profile: string, serial: string) =>
    read().pending?.find(row => row.hardware === hardware(serial) && row.owner === owner(profile))

  return {
    lessonDevice(profile: string, serial: string, site: string) {
      const rows = read().lessons ?? []
      let key = rows.find(row => row.hardware === hardware(serial) && row.owner === owner(profile))

      if (!this.owned(profile, serial) || manual(serial)) { throw new UsbError('当前手机不能开始示范。') }

      if (!key) {
        key = { id: randomUUID(), owner: owner(profile), hardware: hardware(serial) }
        save(read().devices, read().pending, read().controls, [...rows, key])
      }

      return digest(key.id, site)
    },
    controlId(profile: string, serial: string) {
      const row = manual(serial)

      if (row && row.owner !== owner(profile)) { throw new UsbError('设备不可用。') }

      return row?.id
    },
    pause(profile: string, serial: string) {
      if (!this.owned(profile, serial) || manual(serial)) { throw new UsbError('手机正在人工接管。') }
      const entry = { id: randomUUID(), owner: owner(profile), hardware: hardware(serial) }
      save(read().devices, read().pending, [...(read().controls ?? []), entry])

      return entry.id
    },
    resume(profile: string, serial: string, id: string) {
      if (this.controlId(profile, serial) !== id) { throw new UsbError('接管状态已变化，请重新连接。') }
      save(read().devices, read().pending, read().controls?.filter(row => row.id !== id))
    },
    pendingCopy,
    beginCopy(profile: string, serial: string, copy: PhoneCopy) {
      const entry = { ...copy, owner: owner(profile), hardware: hardware(serial) }

      if (!validPending(entry) || pendingCopy(profile, serial) || !this.owned(profile, serial)) {
        throw new UsbError('请先核对上次传输的结果。')
      }

      save(read().devices, [...(read().pending ?? []), entry])
    },
    finishCopy(profile: string, serial: string, copy: PhoneCopy) {
      const entry = pendingCopy(profile, serial)

      if (entry?.id !== copy.id) { throw new UsbError('传输登记已变化，请重新连接。') }
      save(read().devices, read().pending?.filter(item => item !== entry))
    },
    retire(profile: string, renamed?: string | null) {
      const { devices, pending = [], controls = [], lessons = [] } = read()
      const remaining = lessons.filter(row => row.owner !== owner(profile))
      const retained = devices.filter(row => row.owner !== owner(profile))
      const receipts = pending.filter(row => row.owner !== owner(profile))
      const held = controls.filter(row => row.owner === owner(profile))

      if (retained.length === devices.length && receipts.length === pending.length && !held.length &&
        remaining.length === lessons.length) { return false }

      try {
        // Only the safety interlock follows a rename. Device authorizations never do.
        const rest = controls.filter(row => row.owner !== owner(profile))

        if (renamed) { rest.push(...held.map(row => ({ ...row, owner: owner(renamed) }))) }
        save(retained, receipts, rest, remaining)

        return receipts.length !== pending.length
      } catch (error) {
        retirementFailed = true
        throw error
      }
    },
    revision: () => read().revision,
    list: (profile: string) => read().devices.filter(row => row.owner === owner(profile)),
    owned: (profile: string, serial: string) => {
      const record = find(serial)
      const hold = manual(serial)

      return (!record || record.owner === owner(profile)) && (!hold || hold.owner === owner(profile))
    },
    matches: (row: PhoneBinding, serial: string, guid: string) =>
      row.hardware === hardware(serial) && row.wireless === wireless(guid),
    current: (row: PhoneBinding) => read().devices.some(item => item.id === row.id && item.generation === row.generation),
    bind(profile: string, serial: string, guid: string, revision: string) {
      const prior = find(serial)

      if (revision !== read().revision || !this.owned(profile, serial)) {
        throw new UsbError('设备不可用或登记已变化，请核对手机上的配对记录。')
      }

      const record = { id: prior?.id ?? randomUUID(), generation: randomUUID(),
        owner: owner(profile), hardware: hardware(serial), wireless: wireless(guid) }

      save([...read().devices.filter(item => item !== prior), record])

      return record
    },
    remove(profile: string, row: PhoneBinding) {
      if (row.owner !== owner(profile) || !this.current(row)) { throw new UsbError('设备登记已失效，请刷新。') }
      const remaining = read().lessons?.filter(key => key.owner !== row.owner || key.hardware !== row.hardware)
      save(read().devices.filter(item => item.id !== row.id), read().pending, read().controls, remaining)
    },
    hardware
  }
}

export type AndroidBindings = ReturnType<typeof androidBindings>
