import type { PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import type { RecordRow } from '../types'

import type { ImageReview } from './image-review'
import type { PhoneFeedback } from './review-navigation'
import type { Draft, Preview } from './types'

interface Choices {
  image_review?: ImageReview
  phone_feedback?: PhoneFeedback
  sources: RecordRow[]
  required_source_ids?: string[]
  missing_source_ids?: string[]
}

function choicesPath(draft: Draft) {
  const path = '/content/editor-options'

  if (draft.revision) { return path + '?draft_id=' + encodeURIComponent(draft.id) }

  if (!draft.origin.content_id) { return path }

  return path + '?' + new URLSearchParams({
    from_content: draft.origin.content_id, from_revision: draft.origin.content_revision ?? ''
  })
}

export function useChoices(ctx: PluginContext, draft: Draft, preview: Preview | null) {
  const path = choicesPath(draft)
  const [result, setResult] = useState<{ ctx: PluginContext; path: string; choices?: Choices; error?: string }>()
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    let live = true

    setResult(undefined)
    void ctx.rest<Choices>(path).then(value => {
      if (live) { setResult({ ctx, path, choices: value }) }
    }).catch(reason => {
      if (live) { setResult({ ctx, path, error: String(reason) }) }
    })

    return () => { live = false }
  }, [ctx, path, draft.origin.content_revision, preview, refresh])

  const current = result?.ctx === ctx && result.path === path ? result : undefined

  return { choices: current?.choices, error: current?.error, refresh: () => setRefresh(n => n + 1) }
}
