import type { PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'
import type { RecordRow } from './types'

interface CoverJob {
  id: string
  state: string
  asset_id?: string
  error?: string
}

export function useCoverPreview(ctx: PluginContext, id: string) {
  const [candidate, setCandidate] = useState<CoverJob>()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const request = useRef('')
  const running = useRef(false)
  const alive = useRef(false)
  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  async function generate(row: RecordRow) {
    if (running.current) return false
    running.current = true
    setPending(true)
    setError('')
    request.current ||= crypto.randomUUID()
    try {
      let job = await ctx.rest<CoverJob>('/cover-designer', {method:'POST', body:{
        kind:'content', origin_id:id, revision:row.content_revision, version:row.policy_version,
        title:row.title, mode:'ai', quick_preview:true, request_id:request.current
      }})
      while (alive.current && ['queued','running'].includes(job.state)) {
        await new Promise(resolve => window.setTimeout(resolve, 1500))
        if (!alive.current) return false
        job = await ctx.rest<CoverJob>('/cover-designer/' + encodeURIComponent(job.id))
      }
      if (!alive.current) return false
      request.current = ''
      if (job.state !== 'completed' || !job.asset_id) throw new Error(job.error || '封面生成失败，请重试')
      if (job.asset_id === candidate?.asset_id) throw new Error('候选与上一张相同，请再换一张')
      setCandidate(job)
      return true
    } catch (reason) {
      if (alive.current) setError(String(reason))
      return false
    } finally {
      running.current = false
      if (alive.current) setPending(false)
    }
  }

  async function apply() {
    if (!candidate) throw new Error('请先生成封面')
    await ctx.rest('/cover-designer/' + encodeURIComponent(candidate.id) + '/apply', {
      method:'POST', body:{kind:'content', origin_id:id}
    })
  }

  return {candidate, pending, error, generate, apply}
}
