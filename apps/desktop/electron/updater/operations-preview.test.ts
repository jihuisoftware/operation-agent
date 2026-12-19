import { createHash } from 'node:crypto'
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'

import { afterEach, expect, it, vi } from 'vitest'

import { OperationsPreviewStrategy } from './operations-preview'

const filename = 'Operations-Agent-macOS-arm64.dmg'
const dirs: string[] = []

function release(version: string) {
  const tag = 'mac-preview-v' + version

  return { tag_name: tag, prerelease: true, draft: false, published_at: '2026-12-19',
    assets: [{ name: filename, size: 4, state: 'uploaded',
      digest: 'sha256:' + createHash('sha256').update('disk').digest('hex'),
      browser_download_url: `https://github.com/jihuisoftware/operation-agent/releases/download/${tag}/${filename}` }] }
}

function fixture(rows: unknown[], bytes: string) {
  const downloads = mkdtempSync(path.join(os.tmpdir(), 'operations-download-'))
  dirs.push(downloads)
  const reveal = vi.fn()

  const request = vi.fn<typeof fetch>().mockImplementation(async url =>
    String(url).startsWith('https://api.github.com/') ? Response.json(rows) : new Response(bytes))

  const strategy = new OperationsPreviewStrategy({ version: '0.3.0', downloads: () => downloads, reveal,
    progress: vi.fn(), request })

  return { downloads, reveal, request, strategy }
}

afterEach(() => {
  for (const dir of dirs.splice(0)) { rmSync(dir, { recursive: true, force: true }) }
})
it('checks passively, selects the newest numeric version, then saves verified bytes only on request', async () => {
  const { strategy, reveal, request } = fixture([release('0.10.0'), release('0.4.0')], 'disk')
  expect(await strategy.check()).toMatchObject({ updateAvailable: true, latestTag: 'mac-preview-v0.10.0' })
  await strategy.check()
  expect(request).toHaveBeenCalledOnce()
  expect(reveal).not.toHaveBeenCalled()
  expect(await strategy.apply()).toMatchObject({ ok: true, manualRestart: true })
  expect(readFileSync(reveal.mock.calls[0][0], 'utf8')).toBe('disk')
})
it('discards broken or truncated downloads without offering an installer', async () => {
  for (const bytes of ['fake', 'a', 'extra']) {
    const { downloads, strategy, reveal } = fixture([release('0.4.0')], bytes)
    await strategy.check()
    expect((await strategy.apply()).ok).toBe(false)
    expect(reveal).not.toHaveBeenCalled()
    expect(readdirSync(downloads)).toEqual([])
  }
})
it('refuses to downgrade, follow another repository, or use a draft', async () => {
  const invalid = release('0.4.0')
  invalid.assets[0].browser_download_url = 'https://example.invalid/unknown.dmg'
  const { strategy, request } = fixture([release('0.1.1'), invalid, { ...release('0.5.0'), draft: true }], '')
  expect((await strategy.check()).updateAvailable).toBe(false)
  expect((await strategy.apply()).ok).toBe(false)
  expect(request).toHaveBeenCalledOnce()
})
