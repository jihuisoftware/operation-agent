import { describe, expect, it, vi } from 'vitest'

import { BrowserExecution } from './browser-execution'
import { readCollection } from './collection-page'
import sample from './fixtures/content-search.json'
import { runReadSearch, type SearchEndpoint, type SearchRequest } from './read-search'
import type { Guest } from './types'

/** Deliberately no Guest, shell, file or submission surface. */
class ReplayPhone implements SearchEndpoint {
  readonly platform = 'xiaohongshu'
  connected = true
  generation = 1
  constructor(private readonly rows = sample.mobile) {}

  assertCurrent() {
    if (!this.connected || this.generation !== 1) { throw new Error('连接已失效') }
  }

  async search({ keyword, limit }: SearchRequest) {
    return this.rows.filter(row => row.label.includes(keyword)).slice(0, limit).map(row => row.nativeId)
  }
}

describe('content search', () => {
  it('returns one stable observation from both the legacy web reader and a phone replay', async () => {
    const payload = { account_id: 'me', operation: 'search', ...sample.request }
    const guest = { getURL: () => 'https://www.xiaohongshu.com/' } as Guest
    const execution = new BrowserExecution({ kind: 'account', payload, id: 'search', expires: Date.now() / 1000 + 60 }, guest)
    const navigate = vi.fn(async () => {})

    try {
      const web = await readCollection(payload, true, navigate, async () => ({ ready: true, urls: sample.web }), execution)
      const mobile = await runReadSearch(sample.request, new ReplayPhone())
      expect(navigate).toHaveBeenCalledOnce()
      expect(navigate).toHaveBeenCalledWith('https://www.xiaohongshu.com/search_result?keyword=' + encodeURIComponent(sample.request.keyword))
      expect(web.urls).toEqual(sample.web)
      expect(web.observation).toEqual(sample.observation)
      expect(mobile).toEqual(sample.observation)
      expect(JSON.stringify(web.observation)).not.toContain('xsec_token')
      expect(execution.dispatchState).not.toBe('submission_started')
    } finally {
      execution.finish()
    }
  })

  it('keeps a confirmed empty result distinct from transport failure', async () => {
    const device = new ReplayPhone([])
    expect((await runReadSearch(sample.request, device)).ids).toEqual([])
    device.connected = false
    await expect(runReadSearch(sample.request, device)).rejects.toThrow('连接已失效')
  })

  it('ignores a late result after the transport changes', async () => {
    const device = new ReplayPhone()
    const pending = runReadSearch(sample.request, device)
    device.generation += 1
    await expect(pending).rejects.toThrow('连接已失效')
  })

  it.each(sample.invalid)('rejects invalid parameters before any device access: %j', async input => {
    const device = new ReplayPhone()
    const send = vi.spyOn(device, 'search')
    await expect(runReadSearch(input, device)).rejects.toThrow()
    expect(send).not.toHaveBeenCalled()
  })

  it('refuses raw URLs or too many items in place of stable IDs', async () => {
    const device = new ReplayPhone()
    vi.spyOn(device, 'search').mockResolvedValueOnce(sample.web).mockResolvedValueOnce(['id1', 'id2'])
    await expect(runReadSearch(sample.request, device)).rejects.toThrow('来源标识')
    await expect(runReadSearch({ ...sample.request, limit: 1 }, device)).rejects.toThrow('上限')
  })
})
