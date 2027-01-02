import type { PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { DistributionCatalog } from './site-distribution'

interface Receipt {
  state: 'recorded' | 'unconfirmed' | 'conflict'
  releases?: string[]
}

function queryFor(body: Record<string, unknown>) {
  const video = body.video as { sha256: string } | undefined

  // Keep only the receipt fields through a disconnect. Never retain a second
  // approval payload or send the video again to find out what happened.
  return {
    approval_id: crypto.randomUUID().replaceAll('-', ''),
    targets: body.targets as Record<string, string>,
    review: body.review,
    at: body.at ?? '',
    track: body.track === true,
    auto_check: body.auto_check === true,
    video_sha256: video?.sha256 ?? ''
  }
}

type Query = ReturnType<typeof queryFor>

export function useApprovalReceipt(ctx: PluginContext, path: string) {
  const [unresolved, setUnresolved] = useState<Query>()
  const [matched, setMatched] = useState<string[]>([])

  const lookup = async (query: Query) => {
    setUnresolved(query)

    const receipt = await ctx.rest<Receipt>(path + '/approval-status', {
      method: 'POST', body: query, timeoutMs: 15000
    })

    if (receipt.state === 'unconfirmed') {
      throw Error('暂未查到本次批准回执。')
    }

    const ids = receipt.releases
    const expected = Object.keys(query.targets)

    if (receipt.state !== 'recorded' || !Array.isArray(ids) || ids.length !== expected.length ||
        new Set(ids).size !== ids.length) {
      throw Error('本次批准与回执不一致。')
    }

    const catalog = await ctx.rest<DistributionCatalog>(path)
    const found = catalog.releases.filter(row => ids.includes(row.id))

    if (found.length !== ids.length || !expected.every(site => found.some(row => row.site === site))) {
      throw Error('本次批准的分发记录不完整。')
    }

    setUnresolved(undefined)
    setMatched(ids)

    return catalog
  }

  const send = async (body: Record<string, unknown>, protocol?: number) => {
    const query = body.action === 'approve' && protocol === 1 ? queryFor(body) : undefined

    if (body.action === 'approve') {
      setUnresolved(undefined)
      setMatched([])
    }

    try {
      return await ctx.rest<DistributionCatalog>(path, {
        method: 'POST', body: query ? { ...body, approval_id: query.approval_id } : body, timeoutMs: 60000
      })
    } catch (error) {
      if (!query) {throw error}

      try {
        return await lookup(query)
      } catch (failure) {
        throw Error(String(failure) + ' ' + String(error))
      }
    }
  }

  return { send, matched, recheck: unresolved ? () => lookup(unresolved) : undefined }
}
