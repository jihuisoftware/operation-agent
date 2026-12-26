import { Button, ConfirmDialog } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { operator } from './notification-account'
import { type Channel, channelName } from './notification-regions'
import { path, type Session, stale } from './notification-sections'

interface Entry {
  channel: Channel | 'legacy'
  version: number
  blocked: boolean
  previous: boolean
  passes: number
  pause?: string
  erase: string
}

interface Catalog {
  issued: number
  items: Entry[]
}

export interface Library extends Catalog {
  actor: string
  sample: string
  generation: number
  version: number
}

export interface Edit {
  row: Entry
  action: 'pause_list' | 'erase_list'
}

function requestFor(edit: Edit, current: Library | undefined, sample: string, session: Session) {
  const { version, generation } = session.binding

  if (
    !current ||
    current.sample !== sample ||
    current.version !== version ||
    current.generation !== generation ||
    !current.items.includes(edit.row) ||
    Date.now() >= (current.issued + 90) * 1000
  ) {
    throw Error(stale)
  }

  const review = edit.action === 'pause_list' ? edit.row.pause : edit.row.erase

  if (!review) {
    throw Error(stale)
  }

  return { action: edit.action, channel: edit.row.channel, issued: current.issued, review }
}

export async function manage(session: Session, action: 'library' | Edit, current?: Library): Promise<Library> {
  const { guest, binding, api, origin, check } = session

  if (!session.canManage) {
    throw Error('当前后台还不支持独立管理栏目，请先更新。')
  }

  const { actor, sample, principal } = await operator(guest, origin, binding.site)
  check()
  const request = action === 'library' ? { action } : requestFor(action, current, sample, session)

  const result = await api<Catalog>(path, { ...binding, sample, principal, ...request }).catch(error => {
    if (action === 'library') {
      throw error
    }

    throw Error('栏目变更结果未确认。请点「接管并管理栏目」重新查看当前状态。')
  })

  check()

  return { ...result, actor, sample, version: binding.version, generation: binding.generation }
}

function label(row: Entry) {
  return row.channel === 'legacy' ? '旧版单列表' : channelName(row.channel)
}

interface Props {
  library: Library
  run: (edit: Edit) => void
  origin: string
}

export function NotificationLibrary({ library, run, origin }: Props) {
  const [edit, setEdit] = useState<Edit>()
  const erase = edit?.action === 'erase_list'

  return (
    <section aria-label="已学评论栏目" className="space-y-2">
      <p className="break-all">
        {origin} · 账号 {library.actor}
      </p>
      <p>仅管理当前主题的规则。停用或删除会作废对应的预览，保留已接收的消息。</p>
      {!library.items.length && <p role="status">当前账号在本主题没有已学的评论栏目。</p>}
      <ul className="space-y-1">
        {library.items.map(row => (
          <li className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-2" key={row.channel}>
            <div>
              <strong>{label(row)}</strong>
              <p className="text-muted-foreground">
                版本 {row.version} · {row.blocked ? '已停用' : '已验证 ' + row.passes + '/2 次'}
                {row.previous && ' · 有历史版本'}
              </p>
            </div>
            <div className="flex gap-1">
              {row.pause && (
                <Button
                  aria-label={'停用' + label(row)}
                  onClick={() => setEdit({ action: 'pause_list', row })}
                  size="sm"
                  variant="outline"
                >
                  停用
                </Button>
              )}
              <Button
                aria-label={'删除' + label(row)}
                onClick={() => setEdit({ action: 'erase_list', row })}
                size="sm"
                variant="ghost"
              >
                删除
              </Button>
            </div>
          </li>
        ))}
      </ul>
      {edit && (
        <ConfirmDialog
          cancelLabel="取消"
          confirmLabel={erase ? '确认删除规则' : '确认停用规则'}
          description={
            erase
              ? '将删除本栏当前规则和历史版本，无法撤销。已接收的消息不受影响。'
              : '会立即停止使用本栏规则。再次使用需回到对应页面重新示范并验证两次。'
          }
          destructive={erase}
          dismissOnConfirm
          onClose={() => setEdit(undefined)}
          onConfirm={() => run(edit)}
          open
          title={(erase ? '删除' : '停用') + '「' + label(edit.row) + '」的规则？'}
        />
      )}
    </section>
  )
}
