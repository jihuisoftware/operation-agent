import type { PluginContext } from '@hermes/plugin-sdk'

import { checkBackupDrafts } from '../../plugins/operations/writing/backup-drafts'
import { writer } from '../../plugins/operations/writing/controller'
import { journal, localBin, locallySavedDrafts } from '../../plugins/operations/writing/journal'
import { blankDraft, fields } from '../../plugins/operations/writing/types'

const owner = JSON.stringify(['first-save', 'local'])
const scope = JSON.stringify([owner, 'business', 'topic'])
const key = (id: string) => JSON.stringify([scope, id])
const windowId = 'writing-window-id'

async function initialCopy() {
  const id = 'first'
  const draft = { ...blankDraft(id), title: '还没点保存' }

  await journal(key(id), { draft, dirty: true })
  await journal(key('empty'), { draft: blankDraft('empty'), dirty: true })
  const rows = await locallySavedDrafts(scope)

  if (rows.length !== 1 || rows[0].title !== draft.title) {
    throw new Error('首次保存前的输入没有列入本机草稿')
  }

  if ((await locallySavedDrafts(JSON.stringify([owner, 'business', 'other']))).length) {
    throw new Error('本机暂存串入另一个主题')
  }

  await localBin(owner, 'delete', key(id))
  const removed = await localBin(owner, 'list')

  if (removed.length !== 1 || removed[0].name !== draft.title || await journal(key(id))) {
    throw new Error('未发起保存的草稿没有进入本机回收站')
  }

  await localBin(owner, 'restore', key(id))

  if ((await journal(key(id)))?.draft.title !== draft.title) {
    throw new Error('撤回删除后未找回本机草稿')
  }
}

async function reopen(changed: boolean) {
  const id = changed ? 'other-window-edit' : 'ack'
  const draft = { ...blankDraft(id), title: '第一稿' }
  const pending = { request_id: 'original', expected_revision: 0, fields: fields(draft) }
  const edited = { ...draft, title: '等待回执时的改稿' }

  sessionStorage.setItem(windowId, 'first-window')
  await journal(key(id), { draft: edited, pending, dirty: true })
  const listed = (await locallySavedDrafts(scope)).find(row => row.id === id)
  sessionStorage.setItem(windowId, 'second-window')
  const recovery = await journal(key(id))

  if (!recovery) { throw new Error('未读到离线暂存') }

  if (changed) {
    sessionStorage.setItem(windowId, 'first-window')
    await journal(key(id), { draft: { ...edited, title: '另一窗口的新输入' }, pending, dirty: true })
    sessionStorage.setItem(windowId, 'second-window')
  }

  const requests: string[] = []

  const ctx = {
    rest: async (_path: string, options: { body: { request_id: string } }) => {
      requests.push(options.body.request_id)

      return { revision: requests.length, updated: 'now' }
    }
  } as unknown as PluginContext

  const current = writer(ctx, key(id), recovery)

  await current.save()
  current.dispose()
  await current.checkpoint()
  sessionStorage.setItem(windowId, 'third-window')
  const latest = await journal(key(id))

  if (requests.length !== 2 || requests[0] !== pending.request_id || requests[1] === requests[0]) {
    throw new Error('首次请求与后续编辑没有分开保存')
  }

  if (changed) {
    if (latest?.draft.title !== '另一窗口的新输入') { throw new Error('接续草稿覆盖了另一个窗口的新输入') }
  } else if (latest?.dirty || latest?.pending || latest?.draft.revision !== 2 || latest.draft.title !== edited.title) {
    throw new Error('另一个窗口已保存的旧请求在重启后再次出现')
  }

  if (listed?.title !== edited.title) { throw new Error('离线草稿标题仍显示首次请求的旧内容') }
}

async function backupProbe() {
  const primary = 'shop'

  const record = (topic: string, id: string, business = primary, connection = owner) =>
    JSON.stringify([JSON.stringify([connection, business, topic]), id])

  const local = { ...blankDraft('note'), title: '临时笔记' }
  const edit = { ...local, revision: 3, title: '另一主题的修改' }

  sessionStorage.setItem(windowId, 'backup-one')
  await journal(record('drafts', 'note'), { draft: local, dirty: true })
  await journal(record('other', 'note'), { draft: edit, dirty: true })
  await journal(record('drafts', 'note', 'shop-two'), { draft: local, dirty: true })
  await journal(record('drafts', 'note', primary, JSON.stringify(['first-save', 'isolated'])), { draft: local, dirty: true })
  await journal(record('drafts', 'saved'), { draft: { ...edit, id: 'saved' }, dirty: false })
  await journal(record('drafts', 'bin'), { draft: { ...local, id: 'bin' }, dirty: true })
  await localBin(owner, 'delete', record('drafts', 'bin'))
  const snapshot = await checkBackupDrafts(owner, primary)

  if (snapshot.unavailable || snapshot.drafts.length !== 2 ||
    !snapshot.drafts.some(row => row.topic === 'drafts' && row.first && row.title === local.title) ||
    !snapshot.drafts.some(row => row.topic === 'other' && !row.first && row.title === edit.title)) {
    throw new Error('未同步草稿未正确按业务和主题隔离')
  }

  sessionStorage.setItem(windowId, 'backup-two')
  await journal(record('other', 'note'), {
    draft: { ...edit, title: '另一窗口' }, dirty: true,
    pending: { request_id: 'saving', expected_revision: 3, fields: fields(edit) }
  })
  const second = await checkBackupDrafts(owner, primary)
  const conflict = second.drafts.find(row => row.topic === 'other')

  if (!conflict?.pending || conflict.canOpen || conflict.copies !== 2 ||
    !(await journal(record('other', 'note')))?.pending) {
    throw new Error('备份核对遗漏了另一窗口或修改了待确认请求')
  }
}

export async function firstSaveProbe() {
  const previous = sessionStorage.getItem(windowId)!
  const failures: string[] = []

  try {
    for (const probe of [initialCopy, () => reopen(false), () => reopen(true), backupProbe]) {
      try {
        await probe()
      } catch (error) {
        failures.push(String(error))
      }
    }
  } finally {
    sessionStorage.setItem(windowId, previous)
  }

  if (failures.length) { throw new Error(failures.join(' / ')) }
}
