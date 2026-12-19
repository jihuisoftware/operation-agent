import { isIPv4 } from 'node:net'
import { networkInterfaces } from 'node:os'

import type { Run, UsbTransport } from './android-usb-adb'
import { UsbError } from './android-usb-types'

export interface LocalNetwork {
  address: string
  netmask: string
}

function localNetworks() {
  return Object.values(networkInterfaces()).flatMap(rows => (rows ?? []).filter(row => row.family === 'IPv4' && !row.internal))
}

function numberOf(address: string) {
  return address.split('.').reduce((n, octet) => (n * 256) + Number(octet), 0)
}

export function localAddress(endpoint: string, networks: LocalNetwork[]) {
  const [address, port, extra] = endpoint.split(':')

  if (extra !== undefined || !isIPv4(address) || !/^[1-9]\d{3,4}$/.test(port) || Number(port) < 1024 || Number(port) > 65535 ||
    !/^(?:10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.)/.test(address)) { return false }

  const ip = numberOf(address)

  return !networks.some(row => row.address === address) && networks.some(row => {
    const mask = numberOf(row.netmask)
    const suffix = ip & ~mask

    return mask !== 0 && (ip & mask) === (numberOf(row.address) & mask) && suffix !== 0 && suffix !== ~mask
  })
}

function identity(guid: string) {
  const match = /^adb-([a-zA-Z0-9_.-]{1,128})-[a-zA-Z0-9]{4,32}$/.exec(guid)

  if (!match || /^(?:unknown|null|0+)$/i.test(match[1])) { return null }

  return { serial: match[1], guid }
}

function services(output: string, networks: LocalNetwork[]) {
  return output.split(/\r?\n/).flatMap(line => {
    const [guid, service, address] = line.trim().split(/\s+/)

    if (service !== '_adb-tls-connect._tcp' || !address || !localAddress(address, networks)) { return [] }
    const key = identity(guid)

    return key ? [{ ...key, address }] : []
  })
}

function transport(output: string, name: string) {
  const found = output.split(/\r?\n/).filter(line => line.trim().split(/\s+/)[0] === name)

  if (found.length !== 1) { return }
  const [, state, ...fields] = found[0].trim().split(/\s+/)
  const id = fields.find(token => token.startsWith('transport_id:'))?.slice(13)

  if (state === 'device' && id && /^[1-9]\d{0,14}$/.test(id)) { return id }
}

const unavailable = '无法核对已配对手机，请确认无线调试已开启、处于同一局域网且支持 mDNS。'

export function wifiAdb(run: Run, networks: () => LocalNetwork[] = localNetworks) {
  async function command(args: string[], signal: AbortSignal, secret?: Buffer) {
    signal.throwIfAborted()

    try {
      const output = await run(args, signal, 128 * 1024, secret)

      return output.toString('utf8').trim()
    } catch {
      throw new UsbError(secret ? '配对未确认，请在手机上核对已配对设备后再试。' : unavailable)
    } finally {
      secret?.fill(0)
    }
  }

  function checkAddress(address: string) {
    if (!localAddress(address, networks())) { throw new UsbError('请输入同一局域网内手机显示的私有 IPv4 地址和配对端口。') }
  }

  async function validate(device: UsbTransport, signal: AbortSignal) {
    const name = device.wifi

    const live = services(await command(['mdns', 'services'], signal), networks())
      .filter(item => item.guid + '._adb-tls-connect._tcp' === name)

    if (live.length !== 1 || live[0].address !== device.endpoint) {
      throw new UsbError('手机无线地址或网络已变化，请重新选择手机。')
    }

    if (!name || transport(await command(['devices', '-l'], signal), name) !== device.transport) {
      throw new UsbError(unavailable)
    }

    const serial = await command(['-t', device.transport, 'exec-out', 'getprop', 'ro.serialno'], signal)

    if (serial !== device.serial) { throw new UsbError('手机身份已变化，请断开后重新配对。') }
  }

  return {
    checkAddress, validate,
    async pair(address: string, code: string, signal: AbortSignal) {
      checkAddress(address)

      if (!/^\d{6}$/.test(code)) { throw new UsbError('请填写手机显示的六位配对码。') }
      const reply = await command(['pair', address], signal, Buffer.from(code + '\n'))
      const match = /Successfully paired to ([0-9.:]+) \[guid=([\w.-]+)\]$/.exec(reply)
      const device = match?.[1] === address ? identity(match[2]) : null

      if (!device) { throw new UsbError('无法确认配对身份。请核对配对码和手机上的已配对设备。') }

      return device
    },
    async resolve(matches: (serial: string, guid: string) => boolean, signal: AbortSignal): Promise<UsbTransport> {
      // Ask the local ADB service only after the user selects a saved phone.
      // Never probe address ranges or fall back to an unverified TCP endpoint.
      const available = services(await command(['mdns', 'services'], signal), networks())
        .filter(item => matches(item.serial, item.guid))

      if (available.length !== 1) { throw new UsbError(unavailable) }
      const [device] = available
      const name = device.guid + '._adb-tls-connect._tcp'
      let id = transport(await command(['devices', '-l'], signal), name)

      if (!id) {
        await command(['connect', name], signal)
        id = transport(await command(['devices', '-l'], signal), name)
      }

      if (!id) { throw new UsbError(unavailable) }
      const selected = { serial: device.serial, wifi: name, endpoint: device.address, port: '', transport: id, model: 'Android', state: 'device' as const }
      await validate(selected, signal)

      return selected
    }
  }
}
