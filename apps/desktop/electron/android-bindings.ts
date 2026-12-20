import { createHash, randomUUID } from 'node:crypto'
import { existsSync, readFileSync, renameSync, statSync, unlinkSync, writeFileSync } from 'node:fs'

import { type PhoneAsset, type PhoneCleanup, type PhoneCopyView, UsbError } from './android-usb-types'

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

type Channel = PhoneCopyView['channel']
type CopyIssue = NonNullable<PhoneCopyView['issue']>

interface Stamp {
  asset: string
  channel: Channel
  checked: number
  issue?: CopyIssue
}

interface Pending extends PhoneCopy, Control, Partial<Stamp> {}

interface Receipt extends Control, Stamp {
  suffix: string
  status: 'saved' | 'missing' | 'changed'
}

interface Directory {
  salt: string
  revision: string
  devices: PhoneBinding[]
  pending?: Pending[]
  controls?: Control[]
  lessons?: Control[]
  copies?: Receipt[]
  cleanups?: Cleanup[]
}

interface Cleanup extends PhoneCleanup {
  owner: string
}

function digest(salt: string, key: string) {
  return createHash('sha256').update(salt).update(key).digest('hex')
}

const token = /^[a-f0-9-]{36}$/
const hash = /^[a-f0-9]{64}$/

function validCleanup(row: Cleanup) {
  return hash.test(row.owner) && Number.isSafeInteger(row.at) && row.at > 0 && row.at < 8640000000000000 &&
    Number.isSafeInteger(row.copies) && row.copies >= 0 && typeof row.teaching === 'boolean' &&
    typeof row.pending === 'boolean' && typeof row.held === 'boolean'
}

function validRows<T>(rows: T[] | undefined, validate: (row: T) => boolean) {
  return rows === undefined || (Array.isArray(rows) && rows.every(validate))
}

function valid(row: PhoneBinding) {
  return token.test(row.id) && token.test(row.generation) && hash.test(row.owner) &&
    hash.test(row.hardware) && hash.test(row.wireless)
}

function validStamp(row: Partial<Stamp>) {
  return typeof row.asset === 'string' && hash.test(row.asset) && (row.channel === 'wifi' || row.channel === 'usb') &&
    (row.issue === undefined || ['partial', 'incomplete', 'changed'].includes(row.issue)) &&
    typeof row.checked === 'number' && Number.isSafeInteger(row.checked) && row.checked > 0 && row.checked < 8640000000000000
}

function validReceipt(row: Receipt) {
  return validStamp(row) && typeof row.id === 'string' && token.test(row.id) && ['png', 'jpg', 'jpeg', 'webp'].includes(row.suffix) &&
    hash.test(row.owner) && hash.test(row.hardware) && ['saved', 'missing', 'changed'].includes(row.status)
}

function validPending(row: Pending) {
  if (row.asset !== undefined && !validStamp(row)) { return false }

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
        !validRows(parsed.cleanups, validCleanup) ||
        (parsed.lessons !== undefined && !validControls(parsed.lessons, true)) ||
        !validRows(parsed.copies, validReceipt) || !validRows(parsed.pending, validPending) ||
        !parsed.devices.every(valid)) { throw new Error() }

      directory = parsed

      return parsed
    } catch {
      throw new UsbError('本机设备登记无法读取，已停止连接。请先检查本机数据。')
    }
  }

  function save(changes: Partial<Omit<Directory, 'salt' | 'revision'>>) {
    const next = { ...read(), ...changes, revision: randomUUID() }
    const path = file()
    const temp = path + '.' + next.revision + '.tmp'

    try {
      const data = JSON.stringify(next)

      if (Buffer.byteLength(data) > 1024 * 1024) { throw new Error() }
      writeFileSync(temp, data, { flag: 'wx', mode: 0o600, flush: true })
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

  const assetKey = (profile: string, ref: PhoneAsset) =>
    digest(owner(profile), [ref.business, ref.topic, ref.digest].join(':'))

  const label = (profile: string, key: string) => digest(owner(profile), 'phone:' + key).slice(0, 8)

  const priorCopy = (profile: string, serial: string, asset: string) =>
    read().copies?.find(row => row.hardware === hardware(serial) && row.owner === owner(profile) && row.asset === asset)

  function remember(row: Receipt, pending = read().pending) {
    const other = (read().copies ?? []).filter(item =>
      item.asset !== row.asset || item.hardware !== row.hardware || item.owner !== row.owner)

    // Bound completed evidence independently of pending operations. Never evict an in-flight marker.
    save({ pending, copies: [row, ...other.slice(0, 1023)] })
  }

  return {
    label: (profile: string, serial: string) => label(profile, hardware(serial)),
    history(profile: string, serial: string | undefined, ref: PhoneAsset): PhoneCopyView[] {
      const asset = assetKey(profile, ref)
      const selected = serial ? hardware(serial) : undefined
      const rows = new Map<string, PhoneCopyView>()

      for (const row of [...read().copies ?? [], ...read().pending ?? []]) {
        if (row.owner !== owner(profile) || row.asset !== asset || !row.channel || !row.checked) { continue }
        const status = 'status' in row ? row.status : 'pending'
        const issue = (status === 'pending' || status === 'changed') && row.issue

        rows.set(row.hardware, { label: label(profile, row.hardware), current: row.hardware === selected,
          channel: row.channel, checked: row.checked, status, ...(issue ? { issue } : {}) })
      }

      return [...rows.values()].sort((a, b) => Number(b.current) - Number(a.current) || b.checked - a.checked)
    },
    existing(profile: string, serial: string, ref: PhoneAsset): PhoneCopy | undefined {
      const row = priorCopy(profile, serial, assetKey(profile, ref))

      if (row && row.status !== 'missing') { return { id: row.id, suffix: row.suffix, digest: ref.digest } }
    },
    rechecked(profile: string, serial: string, ref: PhoneAsset, copy: PhoneCopy, result: Receipt['status'] | CopyIssue, channel: Channel) {
      const row = priorCopy(profile, serial, assetKey(profile, ref))

      if (row?.id !== copy.id || row.status === 'missing' || pendingCopy(profile, serial)) {
        throw new UsbError('传输登记已变化，请重新连接。')
      }

      // Older desktops understand 'changed' and must still refuse to overwrite.
      const issue = result === 'partial' || result === 'incomplete' ? result : undefined
      const status = result === 'saved' || result === 'missing' ? result : 'changed'
      remember({ ...row, checked: Date.now(), status, channel, issue })
    },
    lessonAliases(profile: string, serial: string, sites: string[]) {
      const key = read().lessons?.find(row => row.hardware === hardware(serial) && row.owner === owner(profile))

      if (!this.owned(profile, serial) || manual(serial)) { throw new UsbError('当前手机无法查询教学记录。') }

      return key ? Object.fromEntries(sites.map(site => [site, digest(key.id, site)])) : {}
    },
    deviceAlias(profile: string, serial: string, site: string) {
      const rows = read().lessons ?? []
      let key = rows.find(row => row.hardware === hardware(serial) && row.owner === owner(profile))

      if (!this.owned(profile, serial) || manual(serial)) { throw new UsbError('当前手机不能开始示范。') }

      if (!key) {
        key = { id: randomUUID(), owner: owner(profile), hardware: hardware(serial) }
        save({ lessons: [...rows, key] })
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
      save({ controls: [...(read().controls ?? []), entry] })

      return entry.id
    },
    resume(profile: string, serial: string, id: string) {
      if (this.controlId(profile, serial) !== id) { throw new UsbError('接管状态已变化，请重新连接。') }
      save({ controls: read().controls?.filter(row => row.id !== id) })
    },
    pendingCopy,
    notePending(profile: string, serial: string, copy: PhoneCopy, issue: CopyIssue, channel: Channel) {
      const entry = pendingCopy(profile, serial)

      if (entry?.id !== copy.id) { throw new UsbError('传输登记已变化，请重新连接。') }

      if (!entry.asset) { return }

      const update = { ...entry, issue, channel, checked: Date.now() }
      save({ pending: read().pending?.map(row => row === entry ? update : row) })
    },
    beginCopy(profile: string, serial: string, copy: PhoneCopy, ref: PhoneAsset, channel: Channel) {
      const entry = { ...copy, owner: owner(profile), hardware: hardware(serial),
        asset: assetKey(profile, ref), checked: Date.now(), channel }

      if (!validPending(entry) || pendingCopy(profile, serial) || !this.owned(profile, serial) || this.existing(profile, serial, ref)) {
        throw new UsbError('请先核对上次传输的结果。')
      }

      save({ pending: [...(read().pending ?? []), entry] })
    },
    finishCopy(profile: string, serial: string, copy: PhoneCopy, status: Receipt['status'], channel: Channel) {
      const entry = pendingCopy(profile, serial)

      if (entry?.id !== copy.id) { throw new UsbError('传输登记已变化，请重新连接。') }
      const rest = read().pending?.filter(item => item !== entry)

      if (!entry.asset) { return save({ pending: rest }) }
      const { id, suffix, asset, hardware, owner } = entry
      remember({ id, suffix, asset, hardware, owner, checked: Date.now(), status, channel }, rest)
    },
    retire(profile: string, renamed?: string | null) {
      const { devices, pending = [], controls = [], lessons = [], copies = [], cleanups = [] } = read()
      const retainedCleanups = cleanups.filter(row => row.owner !== owner(profile))
      const others = copies.filter(row => row.owner !== owner(profile))
      const remaining = lessons.filter(row => row.owner !== owner(profile))
      const retained = devices.filter(row => row.owner !== owner(profile))
      const receipts = pending.filter(row => row.owner !== owner(profile))
      const held = controls.filter(row => row.owner === owner(profile))

      if (retained.length === devices.length && receipts.length === pending.length && !held.length &&
        remaining.length === lessons.length && others.length === copies.length &&
        retainedCleanups.length === cleanups.length) { return false }

      try {
        // Only the safety interlock follows a rename. Device authorizations never do.
        const rest = controls.filter(row => row.owner !== owner(profile))

        if (renamed) { rest.push(...held.map(row => ({ ...row, owner: owner(renamed) }))) }
        save({ devices: retained, pending: receipts, controls: rest, lessons: remaining,
          copies: others, cleanups: retainedCleanups })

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

      save({ devices: [...read().devices.filter(item => item !== prior), record] })

      return record
    },
    lastCleanup(profile: string): PhoneCleanup | undefined {
      const record = read().cleanups?.find(item => item.owner === owner(profile))

      if (!record) { return }
      const { at, copies, teaching, pending, held } = record

      return { at, copies, teaching, pending, held }
    },
    remove(profile: string, row: PhoneBinding) {
      if (row.owner !== owner(profile) || !this.current(row)) { throw new UsbError('设备登记已失效，请刷新。') }
      const { devices, pending = [], controls = [], lessons = [], copies = [], cleanups = [] } = read()
      const matches = (key: Control) => key.owner === row.owner && key.hardware === row.hardware
      const remaining = copies.filter(key => !matches(key))

      // Never retain a device identifier in the cleanup summary. Pending transfers and
      // manual control must survive revocation until independently reconciled.
      const cleanup = { owner: row.owner, at: Date.now(), copies: copies.length - remaining.length,
        teaching: lessons.some(matches), pending: pending.some(matches), held: controls.some(matches) }

      const others = cleanups.filter(item => item.owner !== row.owner).slice(0, 63)

      save({ devices: devices.filter(item => item.id !== row.id), lessons: lessons.filter(key => !matches(key)),
        copies: remaining, cleanups: [cleanup, ...others] })
    },
    hardware
  }
}

export type AndroidBindings = ReturnType<typeof androidBindings>
