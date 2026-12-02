import { host } from '@hermes/plugin-sdk'

import { $workspaces, ownerKey, scopePath } from '../workspace-state'

export function scopedWritingLink(path: string) {
  const scope = $workspaces.get()[ownerKey(host.state.requestOwner.get())]?.selected

  return scope ? scopePath(path, scope) : path
}

export function writingPath(query = '') {
  return scopedWritingLink('/create' + (query ? '?' + query : ''))
}

export function openWriter(fromContent = '', options: {cover?: boolean; cursor?: string} = {}) {
  const next = new URLSearchParams()
  if (fromContent) next.set('from_content', fromContent)
  next.set('new', crypto.randomUUID())
  if (options.cover) next.set('panel', 'cover')
  const [path, search] = window.location.hash.slice(1).split('?')
  if (path === '/content') {
    const source = new URLSearchParams(search)
    const back = new URLSearchParams()
    for (const key of ['tab', 'record', 'status']) {
      if (source.get(key)) back.set(key, source.get(key)!)
    }
    if (options.cursor) back.set('before', options.cursor)
    if (fromContent) back.set('focus', fromContent)
    next.set('return', back.toString())
  }
  host.navigate(writingPath(next.toString()))
}
