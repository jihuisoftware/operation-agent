import type { ComposerAttachment } from '@/store/composer'

export function buildContextText(visibleText: string, atts: ComposerAttachment[]): string {
  // atts may be the post-sync array, which can reintroduce holes; filter
  // before touching a.refText / a.kind.
  const present = atts.filter((a): a is ComposerAttachment => Boolean(a))

  const contextRefs = present
    .map(a => a.refText)
    .filter(Boolean)
    .join('\n')

  // Terminal fences live inside visibleText (frozen above / at enqueue).
  return (
    [contextRefs, visibleText].filter(Boolean).join('\n\n') ||
    (present.some(a => a.kind === 'image') ? 'What do you see in this image?' : '')
  )
}

export function uploadedImages(attachments: ComposerAttachment[]) {
  return attachments.filter(attachment => attachment.kind === 'image' && attachment.mime)
    .map(attachment => ({ path: attachment.path!, mime: attachment.mime! }))
}

export function submissionAttachments(input: ComposerAttachment[]) {
  // Draft restoration can leave holes in the array.
  const attachments = input.filter((item): item is ComposerAttachment => Boolean(item))
  const titlePreview = attachments.find(item => typeof item.titlePreview === 'string' && item.titlePreview.trim())?.titlePreview
  return { attachments, titlePreview }
}
