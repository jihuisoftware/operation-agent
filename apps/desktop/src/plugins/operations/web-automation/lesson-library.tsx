import { Button, ConfirmDialog } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { Api, Guest } from '../types'

import { operator } from './lesson-account'
import { type LayoutVersion, LessonSuspension, LessonVersions, type Suspension, validVersions, versionLabel } from './lesson-versions'
import { type Channel, channelName } from './notification-regions'

const groups = {
  comments: {
    path: '/worker/notification-lesson',
    pause: 'pause_list',
    erase: 'erase_list',
    restore: 'restore_list',
    name: '评论栏目',
    unsupported: '当前后台还不支持独立管理栏目，请先更新。',
    unknown: '栏目变更结果未确认。请点「接管并管理栏目」重新查看当前状态。',
    note: '仅管理当前主题的规则。变更后原预览失效，已接收的消息保留。',
    remove: '将删除本栏当前规则和历史版本，无法撤销。已接收的消息不受影响。',
    stop: '会立即停止使用本栏规则。再次使用需回到对应页面重新示范并验证两次。'
  },
  draft: {
    path: '/worker/draft-lesson',
    pause: 'pause_draft',
    erase: 'erase_draft',
    restore: 'restore_draft',
    name: '草稿规则',
    unsupported: '当前后台还不支持独立管理草稿规则，请先更新。',
    unknown: '草稿规则变更结果未确认。请点「接管并管理草稿规则」重新查看当前状态。',
    note: '仅影响当前主题和站内账号。变更后原预览失效，稿件和已有的填写记录仍保留。',
    remove: '将删除本主题在此账号下的当前草稿规则和历史版本，无法撤销。不会删除稿件或解除同文防重。',
    stop: '将立即停止使用这版规则，保留历史版本。再次使用需在空白草稿页重新示范并验证两次。'
  }
} as const

type Group = keyof typeof groups
const stale = '页面、账号或计划已变化，请重新查看规则。'

export interface LibrarySession {
  canManage: boolean
  canRestore?: boolean
  api: Api
  guest: Guest
  origin: string
  check: () => void
  binding: { site: string; worker: string; version: number; generation: number; local: true }
}

interface Entry {
  channel: Channel | 'legacy' | 'draft'
  version: number
  blocked: boolean
  suspension?: Suspension
  previous: boolean
  passes: number
  pause?: string
  erase: string
  versions?: LayoutVersion[]
}

interface Catalog {
  issued: number
  items: Entry[]
}

export interface Library extends Catalog {
  group: Group
  actor: string
  sample: string
  generation: number
  version: number
}

export type Edit = { row: Entry; action: 'pause' | 'erase' } | { row: Entry; action: 'restore'; target: LayoutVersion }

export function managementNotice(edit: Edit, name: string) {
  if (edit.action === 'restore') {
    return `已将${name}回退为新版本 ${edit.row.version + 1}。请重新打开两个对应页面验证，当前进度为 0/2。`
  }

  return (edit.action === 'pause' ? '已停用' : '已删除') + name + '。'
}

export async function checkedAccount(group: Group, session: LibrarySession, current?: Library) {
  if (!session.canManage) {
    throw Error(groups[group].unsupported)
  }

  const { binding, guest, origin, check } = session
  check()
  const account = await operator(guest, origin, binding.site)
  check()

  if (
    current &&
    (current.group !== group ||
      current.sample !== account.sample ||
      current.version !== binding.version ||
      current.generation !== binding.generation ||
      Date.now() >= (current.issued + 90) * 1000)
  ) {
    throw Error(stale)
  }

  return account
}

function requestFor(group: Group, edit: Edit, current: Library | undefined) {
  if (!current || !current.items.includes(edit.row)) {
    throw Error(stale)
  }

  if (edit.action === 'restore') {
    if (!edit.row.versions?.includes(edit.target)) { throw Error(stale) }

    return { action: groups[group].restore, channel: edit.row.channel, issued: current.issued,
      review: edit.target.restore, target_version: edit.target.version }
  }

  const review = edit.row[edit.action]

  if (!review) {
    throw Error(stale)
  }

  return { action: groups[group][edit.action], channel: edit.row.channel, issued: current.issued, review }
}

function validEntry(group: Group, row: Entry) {
  const channel =
    group === 'draft'
      ? row.channel === 'draft'
      : /^(legacy|(main|articles|videos|posts):(comments|replies|combined))$/.test(row.channel)

  return (
    channel &&
    Number.isSafeInteger(row.version) &&
    [0, 1, 2].includes(row.passes) &&
    typeof row.blocked === 'boolean' &&
    typeof row.erase === 'string' &&
    (row.blocked ? row.pause === undefined : typeof row.pause === 'string') &&
    (row.versions === undefined || validVersions(row.versions, row.version, group === 'draft'))
  )
}

function validate(group: Group, result: Catalog, action: 'library' | Edit) {
  if (
    !Number.isSafeInteger(result.issued) ||
    !Array.isArray(result.items) ||
    Date.now() >= (result.issued + 90) * 1000
  ) {
    throw Error(stale)
  }

  // The library spans all taught pages, not just one page's visible lists.
  const seen = new Set<string>()

  for (const row of result.items) {
    if (!validEntry(group, row) || seen.has(row.channel)) {
      throw Error(stale)
    }

    seen.add(row.channel)
  }

  if (action !== 'library') {
    const changed = result.items.find(row => row.channel === action.row.channel)

    if (action.action === 'restore') {
      if (!changed || changed.version !== action.row.version + 1 || changed.passes !== 0 || changed.blocked) {
        throw Error(stale)
      }
    } else if (action.action === 'pause' ? !changed?.blocked : changed) {
      throw Error(stale)
    }
  }
}

export async function manage(
  group: Group,
  session: LibrarySession,
  action: 'library' | Edit,
  current?: Library
): Promise<Library> {
  const { binding, api } = session
  const labels = groups[group]

  if (action !== 'library' && action.action === 'restore' && !session.canRestore) { throw Error(stale) }
  const { actor, sample, principal, document } = await checkedAccount(group, session, action === 'library' ? undefined : current)
  const request = action === 'library' ? { action } : requestFor(group, action, current)

  try {
    const result = await api<Catalog>(labels.path, { ...binding, sample, principal,
      ...(session.canRestore ? { document } : {}), ...request })

    const fresh = await checkedAccount(group, session)

    if (fresh.sample !== sample) {
      throw Error(stale)
    }

    validate(group, result, action)

    if (!session.canRestore && result.items.some(r => r.versions)) { throw Error(stale) }

    return { ...result, actor, sample, group, version: binding.version, generation: binding.generation }
  } catch (error) {
    if (action === 'library') {
      throw error
    }

    throw Error(labels.unknown)
  }
}

function label(row: Entry) {
  if (row.channel === 'draft') {
    return '草稿字段'
  }

  return row.channel === 'legacy' ? '旧版单列表' : channelName(row.channel)
}

interface Props {
  library: Library
  run: (edit: Edit) => void
  origin: string
}

export function LessonLibrary({ library, run, origin }: Props) {
  const [edit, setEdit] = useState<Edit>()
  const erase = edit?.action === 'erase'
  const copy = groups[library.group]

  return (
    <section aria-label={'已学' + copy.name} className="space-y-2">
      <p className="break-all">
        {origin} · 账号 {library.actor}
      </p>
      <p>{copy.note}</p>
      {!library.items.length && <p role="status">当前账号在本主题没有已学的{copy.name}。</p>}
      <ul className="space-y-1">
        {library.items.map(row => (
          <li className="flex flex-wrap items-center justify-between gap-2 rounded-md border p-2" key={row.channel}>
            <div>
              <strong>{label(row)}</strong>
              <p className="text-muted-foreground">
                版本 {row.version} · {row.blocked ? '已停用' : '已验证 ' + row.passes + '/2 次'}
                {row.previous && ' · 有历史版本'}
              </p>
              <LessonSuspension draft={library.group === 'draft'} state={row} />
            </div>
            <div className="flex gap-1">
              {row.pause && (
                <Button
                  aria-label={'停用' + label(row)}
                  onClick={() => setEdit({ action: 'pause', row })}
                  size="sm"
                  variant="outline"
                >
                  停用
                </Button>
              )}
              <Button
                aria-label={'删除' + label(row)}
                onClick={() => setEdit({ action: 'erase', row })}
                size="sm"
                variant="ghost"
              >
                删除
              </Button>
            </div>
            {!!row.versions?.length && <LessonVersions name={label(row)} select={target => setEdit({ action: 'restore', row, target })} versions={row.versions} />}
          </li>
        ))}
      </ul>
      {edit && (
        <ConfirmDialog
          cancelLabel="取消"
          confirmLabel={edit.action === 'restore' ? '确认回退规则' : erase ? '确认删除规则' : '确认停用规则'}
          description={origin + ' · 账号 ' + library.actor + '。' + (edit.action === 'restore'
            ? `把${versionLabel(edit.target)} 保存为版本 ${edit.row.version + 1}。原预览失效，需重新验证两次。不会填写、发布或收取消息。`
            : erase ? copy.remove : copy.stop)}
          destructive={erase}
          dismissOnConfirm
          onClose={() => setEdit(undefined)}
          onConfirm={() => run(edit)}
          open
          title={{ restore: '回退', erase: '删除', pause: '停用' }[edit.action] + '「' + label(edit.row) + '」的规则？'}
        />
      )}
    </section>
  )
}
