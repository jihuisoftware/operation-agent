import { host } from '@hermes/plugin-sdk'
import { type MouseEvent, type ReactNode, useEffect, useRef } from 'react'

import { collectedNoteId, openCollectedNote } from '../operations/collected-note-navigation'
import { $boardSlug, fetchCollectedNote, kanbanConnectionScope } from './api'
import type { KanbanComment } from './types'

interface Props { children: ReactNode; comments: KanbanComment[]; task: string; onOpened: () => void }

export function CollectedNoteLinks({ children, comments, task, onOpened }: Props) {
  const request = useRef(0)
  useEffect(() => () => { request.current++ }, [])

  const open = (event: MouseEvent) => {
    const anchor = event.target instanceof Element && event.target.closest('a[href]')
    if (!anchor || !(anchor instanceof HTMLAnchorElement)) return
    const area = anchor.closest<HTMLElement>('[data-collection-receipt]')
    const note = collectedNoteId(anchor.href)
    if (!area || !note) return
    const receipts = comments.filter(comment => comment.author === '运营采集' &&
      (!area.dataset.collectionReceipt || area.dataset.collectionReceipt === String(comment.id)) &&
      comment.body.split('\n').some(line => /^(已保存|已在本主题)：/.test(line) &&
        line.trimEnd().endsWith(' https://www.xiaohongshu.com/explore/' + note)))
    if (!receipts.length) return
    event.preventDefault()
    event.stopPropagation()
    if (receipts.length > 1) {
      host.notify({ kind: 'info', message: '这篇笔记有多条采集回执，请点击对应回执中的链接。' })
      return
    }
    const serial = ++request.current
    const scope = kanbanConnectionScope()
    const board = $boardSlug.get()
    const current = () => serial === request.current && scope === kanbanConnectionScope() && board === $boardSlug.get()
    void fetchCollectedNote(task, receipts[0].id, 'https://www.xiaohongshu.com/explore/' + note).then(destination => {
      if (!current()) return
      if (!destination.account || collectedNoteId(destination.url) !== note) throw new Error('笔记或绑定账号与回执不一致')
      openCollectedNote({ owner: { ...host.state.requestOwner.get(), account_id: destination.account },
        url: destination.url, current, opened: onOpened })
    }).catch(error => {
      if (current()) host.notify({ kind: 'error', message: '无法打开采集笔记：' + String(error) })
    })
  }

  return <div className="contents" onAuxClickCapture={event => { if (event.button === 1) open(event) }} onClickCapture={open}>
    {children}
  </div>
}
