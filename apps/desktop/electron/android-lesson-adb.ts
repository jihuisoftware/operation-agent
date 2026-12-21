import { articleRoute } from './android-article'
import { parseMetrics } from './android-metrics'
import type { Run, UsbTransport } from './android-usb-adb'
import { UsbError } from './android-usb-types'

export const lab = 'org.operations.lessonlab'
const uri = 'content://org.operations.lessonlab.samples/lesson'
const appName = /^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$/
const unsupported = '无法核对应用版本、安装来源或基础安装包，请检查手机前台应用。'
const sampleError = '未读到教学场样例，请保持教学场在前台，并在手机上明确展示示范或允许试跑。'
const nonce = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/

export interface PhoneApp {
  package: string
  version: string
  installer: string
  digest: string
}

export type TrialMode = 'search' | 'title' | 'summary'

export function phoneLessonReader(run: Run) {
  async function text(device: UsbTransport, signal: AbortSignal, args: string[], max = 4096) {
    signal.throwIfAborted()
    const buffer = await run(['-t', device.transport, 'exec-out', ...args], signal, max)

    try {
      signal.throwIfAborted()

      return buffer.toString('utf8').trim()
    } finally { buffer.fill(0) }
  }

  return {
    async metrics(device: UsbTransport, signal: AbortSignal) {
      return parseMetrics(await text(device, signal, ['content', 'query', '--user', '0', '--uri', 'content://org.operations.inbox.reference/metrics'], 512))
    },
    async article(device: UsbTransport, signal: AbortSignal) {
      const value = await text(device, signal, ['content', 'query', '--user', '0', '--uri', 'content://org.operations.inbox.reference/article'], 512)
      const match = /^Row: 0 reference=(a[12])\.([a-f0-9-]{36})\.([0-9a-f]{64})\.([a-zA-Z/-]{1,15})\.([0-9a-f]{64})$/.exec(value)

      if (!match || !nonce.test(match[2]) || !articleRoute(match[4]) ||
        (match[1] === 'a2') !== match[4].includes('/')) {
        throw new UsbError('没有可用的文章线索。请在手机上允许核对，并保持营运收件在前台。')
      }

      const [, , event, origin, route, address] = match

      return { event, origin, route, address }
    },
    async reference(device: UsbTransport, signal: AbortSignal) {
      const value = await text(device, signal, ['content', 'query', '--user', '0', '--uri', 'content://org.operations.inbox.reference/current'], 512)
      const match = /^Row: 0 reference=(v[12])\.([a-f0-9-]{36})\.([A-Za-z0-9_-]{1,80})\.([A-Za-z0-9_-]{1,80})\.([A-Za-z0-9_-]{0,80})(?:\.([a-f0-9]{64}))?$/.exec(value)

      if (!match || !nonce.test(match[2]) || (match[1] === 'v2' ? !match[5] || !match[6] : !!match[6])) {
        throw new UsbError('未取得有效线索，请在手机上允许读取并保持营运收件在前台。')
      }

      const [, , event, principal, post, comment, reply_digest] = match

      return { event, principal, post, comment, ...(reply_digest ? {reply_digest} : {}) }
    },
    async identify(device: UsbTransport, signal: AbortSignal, name: string): Promise<PhoneApp> {
      if (!appName.test(name) || name.length > 151) { throw new UsbError(unsupported) }

      const response = await text(device, signal,
        ['pm', 'list', 'packages', '-f', '-i', '--show-versioncode', '--user', '0', name], 65536)

      const rows = response.split(/\r?\n/).filter(line => line.includes('=' + name + ' versionCode:'))
      const match = /^package:(\/data\/app\/(?:[a-zA-Z0-9_.~=-]+\/){1,3}base\.apk)=([\w.]+) versionCode:([1-9]\d{0,18}) +installer=([\w.]+)$/.exec(rows[0])

      if (rows.length !== 1 || !match || match[2] !== name || match[1].includes('/../') ||
        (match[4] !== 'null' && !appName.test(match[4]))) { throw new UsbError(unsupported) }

      const sum = await text(device, signal, ['sha256sum', match[1]])

      if (!/^[a-f0-9]{64}\s+/.test(sum) || sum.split(/\s+/).slice(1).join(' ') !== match[1]) { throw new UsbError(unsupported) }

      return { package: name, version: match[3], installer: match[4], digest: sum.slice(0, 64) }
    },
    async observe(device: UsbTransport, signal: AbortSignal) {
      const value = await text(device, signal, ['content', 'query', '--user', '0', '--uri', uri])
      const match = /^Row: 0 lesson=v1\.(alpha|beta)\.(sample|armed|receipt|ready|saved)\.(q[012])\.(none|item[012])\.(none|(?:title|summary)[012])\.([a-f0-9-]{36})(?:\.([a-f0-9]{32}))?$/.exec(value)

      if (!match || !nonce.test(match[6]) || (match[2] === 'saved') !== Boolean(match[7])) { throw new UsbError(sampleError) }

      const [, account, phase, query, result, draft, id] = match

      return { account, phase, query, result, draft, nonce: id, ...(match[7] ? { permit: match[7] } : {}) }
    },
    async saveCard(device: UsbTransport, signal: AbortSignal, id: string, permit: string) {
      if (!nonce.test(id) || !/^[a-f0-9]{32}$/.test(permit)) { throw new UsbError(sampleError) }
      await text(device, signal, ['content', 'call', '--user', '0', '--uri', uri, '--method', 'saveCard', '--arg', id + '.' + permit])
    },
    async rehearse(device: UsbTransport, signal: AbortSignal, id: string, mode: TrialMode) {
      if (!nonce.test(id) || !['search', 'title', 'summary'].includes(mode)) { throw new UsbError(sampleError) }
      // The controlled app separately verifies the foreground, one-shot nonce, timeout and user-selected mode.
      await text(device, signal, ['content', 'call', '--user', '0', '--uri', uri, '--method', 'rehearse', '--arg', id + '.' + mode])
    }
  }
}
