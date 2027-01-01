import { Button, type PluginContext, useValue } from '@hermes/plugin-sdk'

import { useChoices } from './choices'
import type { Writer } from './controller'
import { ImageReviewPanel } from './image-review'
import { PhoneSuggestions } from './phone-feedback'
import type { Preview } from './types'

interface Props {
  controller: Writer
  ctx: PluginContext
  images?: { ids: string[]; clearPreview: () => void }
  preview: Preview | null
}

export function WritingSources({ controller, ctx, images, preview }: Props) {
  const { draft } = useValue(controller.state)
  const { choices, error, refresh } = useChoices(ctx, draft, preview)
  const required = new Set(choices?.required_source_ids)
  const missing = choices?.missing_source_ids ?? []
  const blocked = missing.filter(id => required.has(id)).length
  const removable = missing.filter(id => !required.has(id) && draft.source_ids.includes(id))
  const feedback = choices?.phone_feedback

  return (
    <>
      {feedback && feedback.revision === draft.origin.content_revision && feedback.id === draft.origin.content_id && (
        <PhoneSuggestions controller={controller} feedback={feedback} refresh={refresh} />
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
        <Button onClick={refresh} size="sm" variant="ghost">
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
      {images && (
        <ImageReviewPanel
          choiceError={error}
          controller={controller}
          ctx={ctx}
          ids={images.ids}
          legacy={Boolean(choices && !choices.image_review)}
          refresh={() => {
            images.clearPreview()
            refresh()
          }}
          review={choices?.image_review}
        />
      )}
    </>
  )
}
