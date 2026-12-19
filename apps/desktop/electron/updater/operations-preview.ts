import { createHash } from 'node:crypto'
import { mkdtemp, open, rename, rm } from 'node:fs/promises'
import path from 'node:path'

import type { UpdaterApplyResultWire, UpdaterStatusWire, UpdaterStrategy } from './index'

const REPOSITORY = 'jihuisoftware/operation-agent'
const DMG = 'Operations-Agent-macOS-arm64.dmg'
const FEED = `https://api.github.com/repos/${REPOSITORY}/releases?per_page=30`

interface Candidate {
  tag: string
  version: number[]
  url: string
  size: number
  digest: string
}

function versionParts(value: string): number[] {
  if (!/^\d{1,6}\.\d{1,6}\.\d{1,6}$/.test(value)) {
    throw new Error('无法识别当前版本，请到发行页核对。')
  }

  return value.split('.').map(Number)
}

function compare(a: number[], b: number[]): number {
  return a[0] - b[0] || a[1] - b[1] || a[2] - b[2] || (a[3] ?? 0) - (b[3] ?? 0)
}

function selectRelease(data: unknown, current: string): Candidate | undefined {
  if (!Array.isArray(data)) {
    throw new Error('无法读取发行列表。')
  }

  const installed = versionParts(current)
  let best: Candidate | undefined

  for (const row of data) {
    if (row?.draft !== false || row.prerelease !== true || !row.published_at || !Array.isArray(row.assets)) {
      continue
    }

    const match = /^mac-preview-v(\d{1,6}\.\d{1,6}\.\d{1,6})(?:-r(\d{1,6}))?$/.exec(row.tag_name)

    if (!match) { continue }
    const version = versionParts(match[1])

    if (compare(version, installed) <= 0) { continue }
    version.push(Number(match[2] ?? 0))

    if (best && compare(version, best.version) <= 0) { continue }

    const assets = row.assets.filter((asset: { name: string }) => asset.name === DMG)
    const asset = assets[0]
    const url = `https://github.com/${REPOSITORY}/releases/download/${row.tag_name}/${DMG}`

    if (assets.length !== 1 || asset.state !== 'uploaded' || asset.browser_download_url !== url ||
        !Number.isSafeInteger(asset.size) || asset.size <= 0 || asset.size >= 2 ** 31 ||
        !/^sha256:[a-f0-9]{64}$/.test(asset.digest)) {
      continue
    }

    best = { tag: row.tag_name, url, version, size: asset.size, digest: asset.digest }
  }

  return best
}

interface PreviewHost {
  version: string
  downloads: () => string
  reveal: (file: string) => void
  progress: (percent: number) => void
  request: typeof fetch
}

async function download(host: PreviewHost, candidate: Candidate): Promise<string> {
  const response = await host.request(candidate.url, { signal: AbortSignal.timeout(20 * 60_000) })

  if (!response.ok || !response.body) {
    throw new Error('无法下载安装包，请检查网络后重试。')
  }

  const folder = await mkdtemp(path.join(host.downloads(), 'Operations-Agent-'))
  const partial = path.join(folder, 'download.part')
  const destination = path.join(folder, DMG)
  const reader = response.body.getReader()

  try {
    const hash = createHash('sha256')
    const file = await open(partial, 'wx', 0o600)
    let total = 0
    let progress = -1

    try {
      while (true) {
        const chunk = await reader.read()

        if (chunk.done) { break }
        total += chunk.value.byteLength

        if (total > candidate.size) { throw new Error('安装包长度异常。') }
        hash.update(chunk.value)
        await file.writeFile(chunk.value)
        const percent = Math.floor(100 * total / candidate.size)

        if (percent !== progress) {
          host.progress(percent)
          progress = percent
        }
      }
    } finally {
      await file.close()
    }

    if (total !== candidate.size || 'sha256:' + hash.digest('hex') !== candidate.digest) {
      throw new Error('安装包校验未通过，请重新检查更新。')
    }

    await rename(partial, destination)

    return destination
  } catch (error) {
    await reader.cancel().catch(() => undefined)
    await rm(folder, { recursive: true, force: true })
    throw error
  }
}

// A preview has no Developer ID. Only reveal verified files, never replace
// or restart a running app, and never use the upstream updater's feed.
export class OperationsPreviewStrategy implements UpdaterStrategy {
  readonly mechanism = 'external' as const
  private pinned?: Candidate
  private status?: UpdaterStatusWire

  constructor(private readonly host: PreviewHost) {}

  async check(opts: { force?: boolean } = {}): Promise<UpdaterStatusWire> {
    if (!opts.force && this.status && Date.now() - (this.status.fetchedAt ?? 0) < 3600_000) {
      return this.status
    }

    const base = { supported: true, mechanism: this.mechanism, reason: 'operations-preview',
      currentVersion: this.host.version, fetchedAt: Date.now() }

    try {
      const response = await this.host.request(FEED, { signal: AbortSignal.timeout(15_000) })

      if (!response.ok) { throw new Error('暂时无法访问 GitHub 发行页。') }
      this.pinned = selectRelease(await response.json(), this.host.version)
      this.status = { ...base, updateAvailable: Boolean(this.pinned), latestTag: this.pinned?.tag ?? null,
        message: this.pinned
          ? `发现 ${this.pinned.tag.slice(12)} 轻量预览版（${Math.ceil(this.pinned.size / 1_000_000)} MB），未公证。`
          : '当前已是最新可用的 Mac 轻量预览版。' }
    } catch {
      this.pinned = undefined
      this.status = { ...base, error: 'check-failed', message: '无法检查营运智能体更新，请稍后重试或前往发行页。' }
    }

    return this.status
  }

  async apply(): Promise<UpdaterApplyResultWire> {
    const candidate = this.pinned

    if (!candidate) {
      return { ok: false, error: 'no-release', message: '请先重新检查可用版本。' }
    }

    try {
      const file = await download(this.host, candidate)
      this.host.reveal(file)

      return { ok: true, mechanism: this.mechanism, manualRestart: true,
        message: '安装包已通过 SHA-256 校验。请备份业务，等待任务结束并退出应用，再从下载目录打开 DMG，将新版拖入「应用程序」。预览版未经公证。' }
    } catch (error) {
      return { ok: false, error: 'download-failed',
        message: (error instanceof Error ? error.message : '下载失败。') + ' 当前版本和业务数据未改动。' }
    }
  }
}
