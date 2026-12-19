// Serialized into the page for both intake and pre-submit checks. Keep dependencies inside the function.
export function readNotificationRow(row: HTMLElement, source: string) {
  const sender = row.querySelector<HTMLAnchorElement>('.user-info a[href*="/user/profile/"]')
  const hint = row.querySelector('.interaction-hint span:not(.interaction-time)')?.textContent?.trim() || ''
  const content = row.querySelector('.interaction-content')?.textContent?.trim() || ''
  const actor = sender && new URL(sender.getAttribute('href')!, location.href)

  if (!actor || actor.origin !== location.origin || !hint) { return null }

  // Ignore old rows while the platform switches tabs. Relative times and signed URLs are unstable IDs.
  const rowSource = /^(?:赞|点赞|收藏)/.test(hint) ? 'reaction' : /^(?:开始关注|关注了你)/.test(hint) ? 'follow' :
    /评论|回复|提及|@/.test(hint) ? 'reply' : ''

  if (rowSource !== source) { return null }
  const user = actor.pathname.match(/^\/user\/profile\/([^/]+)\/?$/)?.[1]

  if (!user) { return null }
  const note = row.getAttribute('note-id') || ''
  const quote = row.querySelector('.quote-info')?.textContent?.trim() || ''

  // A notification id can locate a row on the web, but only an explicit comment id spans devices.
  const identity = () => {
    if (source === 'follow') { return { id: user } }
    const comment = row.dataset.commentId
    const id = comment || row.dataset.notificationId || JSON.stringify([user, note, hint, content, quote])

    return source === 'reply' && comment ? { id, comment_id: comment } : { id }
  }

  const time = row.querySelector('.interaction-time')

  return { ...identity(), content, note_id: note, sender_id: user,
    time_label: time?.textContent?.trim(), time_absolute: time?.getAttribute('datetime') || time?.getAttribute('title'),
    text: [sender?.textContent?.trim(), hint, content, quote].filter(Boolean).join(' · ').slice(0, 2000),
    url: actor.origin + actor.pathname, follows_me: source === 'follow',
    already_following: source === 'follow' && /^(互相关注|已关注)$/.test(row.querySelector('.follow-button')?.textContent?.trim() || '') }
}
