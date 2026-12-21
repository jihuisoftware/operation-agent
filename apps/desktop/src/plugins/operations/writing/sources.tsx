import { Button, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import type { RecordRow } from '../types'

import type { Writer } from './controller'
import { PhoneSuggestions } from './phone-feedback'
import type { PhoneFeedback } from './review-navigation'
import type { Draft, Preview } from './types'

interface Choices {
  phone_feedback?: PhoneFeedback
  sources: RecordRow[]
  required_source_ids?: string[]
  missing_source_ids?: string[]
}

interface Props {
  controller: Writer
  ctx: PluginContext
  preview: Preview | null
}

function choicesPath(draft: Draft) {
  const path = '/content/editor-options'

  if (draft.revision) { return path + '?draft_id=' + encodeURIComponent(draft.id) }

  if (!draft.origin.content_id) { return path }

  return path + '?' + new URLSearchParams({
    from_content: draft.origin.content_id, from_revision: draft.origin.content_revision ?? ''
  })
}

export function WritingSources({ controller, ctx, preview }: Props) {
  const { draft } = useValue(controller.state)
  const path = choicesPath(draft)
  const [choices, setChoices] = useState<Choices>()
  const [error, setError] = useState('')
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    let live = true

    setError('')
    setChoices(undefined)
    void ctx.rest<Choices>(path).then(value => {
      if (live) { setChoices(value) }
    }).catch(reason => {
      if (live) { setError(String(reason)) }
    })

    return () => { live = false }
  }, [ctx, path, draft.origin.content_revision, preview, refresh])

  const required = new Set(choices?.required_source_ids)
  const missing = choices?.missing_source_ids ?? []
  const blocked = missing.filter(id => required.has(id)).length
  const removable = missing.filter(id => !required.has(id) && draft.source_ids.includes(id))
  const feedback = choices?.phone_feedback

  return (
    <>
      {feedback && feedback.revision === draft.origin.content_revision && feedback.id === draft.origin.content_id && (
        <PhoneSuggestions controller={controller} feedback={feedback} refresh={() => setRefresh(n => n + 1)} />
      )}
      <details>
        <summary>原创与来源</summary>
        <label className="my-3 block text-sm">
          <input
            checked={draft.original}
            disabled={draft.origin.kind !== 'original'}
            onChange={event => controller.edit({ original: event.target.checked })}
            type="checkbox"
          />{' '}
          我确认这是一篇本人原创手稿
        </label>
        {draft.origin.kind !== 'original' && <p className="text-xs">此稿派生自已有内容，保留原稿依据及权限约束。</p>}
        <Button onClick={() => setRefresh(n => n + 1)} size="sm" variant="ghost">
          {draft.origin.content_revision ? '刷新来源与手机建议' : '刷新来源'}
        </Button>
        {error && <p role="alert">{error}</p>}
        {blocked > 0 && <p role="alert">{blocked} 条原稿来源已不可用。请在回收站恢复资料后刷新来源。</p>}
        {removable.length > 0 && (
          <Button onClick={() => controller.edit({ source_ids: draft.source_ids.filter(id => !removable.includes(id)) })}
            size="sm" variant="outline">
            移除 {removable.length} 条失效引用
          </Button>
        )}
        <div className="max-h-60 overflow-auto">
          {choices?.sources.map(source => (
            <label className="block text-sm" key={source.id}>
              <input
                checked={required.has(source.id) || draft.source_ids.includes(source.id)}
                disabled={required.has(source.id)}
                onChange={event =>
                  controller.edit({
                    source_ids: event.target.checked
                      ? [...draft.source_ids, source.id]
                      : draft.source_ids.filter(id => id !== source.id)
                  })
                }
                type="checkbox"
              />
              {String(source.title || source.id)}{required.has(source.id) && '（原稿来源）'}
            </label>
          ))}
        </div>
      </details>
    </>
  )
}
