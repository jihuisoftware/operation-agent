import { host } from '@hermes/plugin-sdk'
import { useEffect } from 'react'

import { sameLoginOwner, type LoginOwner } from './login-state'
import { $showOperationsBrowser } from './state'
import type { Guest } from './types'
import { ownerKey, showAccount } from './workspace-state'

const OPEN_NOTE = 'operations-open-collected-note'

export function collectedNoteId(href: string) {
  try {
    const url = new URL(href)
    return url.origin === 'https://www.xiaohongshu.com' && !url.username && !url.password
      ? /^\/(?:explore|search_result|discovery\/item)\/([a-f\d]{24})\/?$/i.exec(url.pathname)?.[1].toLowerCase() : undefined
  } catch { return undefined }
}

interface OpenNote {
  owner: LoginOwner
  url: string
  current: () => boolean
  opened: () => void
}

// Kanban and Operations can be loaded separately. Only the mounted account worker handles the click.
export function openCollectedNote(request: OpenNote) {
  if (window.dispatchEvent(new CustomEvent(OPEN_NOTE, { cancelable: true, detail: request }))) {
    throw new Error('该账号的运营画面尚未就绪，请稍后重试')
  }
}

export function useCollectedNoteNavigation(owner: LoginOwner, guest: Guest, select: (platform: string) => void,
  acquire: (confirm: () => boolean) => Promise<boolean>) {
  useEffect(() => {
    let mounted = true
    const handle = (event: Event) => {
      const request = (event as CustomEvent<OpenNote>).detail
      if (!request?.owner.account_id || !sameLoginOwner(request.owner, owner)) return
      event.preventDefault()
      const current = () => mounted && request.current() && ownerKey(host.state.requestOwner.get()) === ownerKey(owner)
      const open = async () => {
        if (!current()) return
        if (!guest.isConnected || !collectedNoteId(request.url)) throw new Error('笔记地址无效或运营网页尚未就绪')
        const acquired = await acquire(() => current() && window.confirm('该账号有网页任务正在执行或排队。接管后打开笔记？当前任务可能中断。'))
        if (!acquired || !current()) return
        showAccount(owner, request.owner.account_id!)
        select('xiaohongshu')
        if ($showOperationsBrowser.get()) host.revealPane('plugin-workspace:operations-browser')
        else $showOperationsBrowser.set(true)
        request.opened()
        await guest.loadURL(request.url)
      }
      void open().catch(error => { if (mounted) host.notify({ kind: 'error', message: '无法打开采集笔记：' + String(error) }) })
    }
    window.addEventListener(OPEN_NOTE, handle)
    return () => { mounted = false; window.removeEventListener(OPEN_NOTE, handle) }
  }, [owner, guest, select, acquire])
}
