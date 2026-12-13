import type { Draft, Fields } from './types'
export interface Pending {
  designer_job_id?: string
  previous_cover?: string
  fields: Fields
  expected_revision: number
  request_id: string
}
export interface Recovery {
  draft: Draft
  dirty: boolean
  pending?: Pending
}

function database(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('operations-writing', 1)
    request.onupgradeneeded = () => request.result.createObjectStore('copies')
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

function windowKey() {
  const key = 'writing-window-id'
  let id = sessionStorage.getItem(key)

  if (!id) {
    id = crypto.randomUUID()
    sessionStorage.setItem(key, id)
  }

  return id
}

interface Entry {
  removed?: number
  key: string
  window: string
  at: number
  value: Recovery
}

export async function journal(key: string, value?: Recovery): Promise<Recovery | undefined> {
  const db = await database(),
    window = windowKey(),
    entryKey = JSON.stringify([key, window])

  return new Promise((resolve, reject) => {
    const tx = db.transaction('copies', value ? 'readwrite' : 'readonly')

    const request = value
      ? tx.objectStore('copies').put({ key, window, at: Date.now(), value } satisfies Entry, entryKey)
      : tx.objectStore('copies').getAll()

    tx.oncomplete = () => {
      db.close()

      if (value) {
        resolve(value)

        return
      }

      const entries = (request.result as Entry[])
        .filter(entry => entry.key === key && !entry.removed)
        .sort((a, b) => b.at - a.at)
      resolve(
        (
          entries.find(entry => entry.window === window) ||
          entries.find(entry => entry.value.dirty || entry.value.pending) ||
          entries[0]
        )?.value
      )
    }

    tx.onerror = () => {
      db.close()
      reject(tx.error)
    }

    tx.onabort = () => {
      db.close()
      reject(tx.error)
    }
  })
}

export async function changeProfile(change: { connectionId: string; profile: string; renamedTo?: string }) {
  const db = await database()

  return new Promise<void>((resolve, reject) => {
    const tx = db.transaction('copies', 'readwrite'),
      copies = tx.objectStore('copies'),
      cursor = copies.openCursor()

    cursor.onsuccess = () => {
      const row = cursor.result

      if (!row) {
        return
      }

      const entry = row.value as Entry

      const [scopeKey, id] = JSON.parse(entry.key),
        [ownerKey, business, topic] = JSON.parse(scopeKey),
        [connection, profile] = JSON.parse(ownerKey)

      if (connection === change.connectionId && profile === change.profile) {
        row.delete()

        if (change.renamedTo) {
          const nextScope = JSON.stringify([JSON.stringify([connection, change.renamedTo]), business, topic])
          const key = JSON.stringify([nextScope, id])
          copies.put({ ...entry, key }, JSON.stringify([key, entry.window]))
        }
      }

      row.continue()
    }

    tx.oncomplete = () => {
      db.close()
      resolve()
    }

    tx.onerror = () => {
      db.close()
      reject(tx.error)
    }
  })
}

// A first save made offline has no server list row until its request is replayed.
export async function locallySavedDrafts(scope: string) {
  const db = await database()
  const prefix = JSON.stringify([JSON.stringify([scope]).slice(0, -1) + ',']).slice(0, -2)
  try {
    const entries = await new Promise<Entry[]>((resolve, reject) => {
      const request = db
        .transaction('copies')
        .objectStore('copies')
        .getAll(IDBKeyRange.bound(prefix, prefix + '\uffff'))
      request.onsuccess = () => resolve(request.result)
      request.onerror = () => reject(request.error)
    })
    const summaries = new Map<string, { id: string; title: string; revision: number; updated: string; local: true }>()
    for (const { value, at, removed } of entries.sort((a, b) => a.at - b.at)) {
      const { draft, pending } = value
      if (removed || draft.revision || pending?.expected_revision !== 0) {
        summaries.delete(draft.id)
      } else {
        summaries.set(draft.id, {
          id: draft.id,
          title: pending.fields.title,
          revision: 0,
          updated: new Date(at).toISOString(),
          local: true
        })
      }
    }
    return [...summaries.values()]
  } finally {
    db.close()
  }
}

export interface RemovedLocal {
  id: string
  kind: 'local'
  created: string
  expires: string
  name: string
}
const retention = 30 * 24 * 60 * 60 * 1000

// A private first-save journal never has to be uploaded just to delete it.
export async function localBin(owner: string, action: 'list' | 'delete' | 'restore' | 'purge', key?: string) {
  if (typeof indexedDB === 'undefined' && action === 'list') return []
  const db = await database()
  try {
    return await new Promise<RemovedLocal[]>((resolve, reject) => {
      const tx = db.transaction('copies', 'readwrite')
      const copies = tx.objectStore('copies')
      const cursor = copies.openCursor()
      const now = Date.now()
      let changed = 0
      const rows = new Map<string, RemovedLocal>()
      cursor.onsuccess = () => {
        const row = cursor.result
        if (!row) return
        const entry: Entry = row.value
        const [scope] = JSON.parse(entry.key)
        if (JSON.parse(scope)[0] === owner) {
          if (entry.removed && entry.removed + retention <= now) row.delete()
          else if (action === 'list' && entry.removed) {
            rows.set(entry.key, {
              id: entry.key,
              kind: 'local',
              name: entry.value.pending?.fields.title || '未命名草稿',
              created: new Date(entry.removed).toISOString(),
              expires: new Date(entry.removed + retention).toISOString()
            })
          } else if (entry.key === key) {
            if (
              entry.value.draft.revision ||
              entry.value.pending?.expected_revision !== 0 ||
              Boolean(entry.removed) === (action === 'delete')
            ) {
              tx.abort()
              return
            }
            if (action === 'purge') row.delete()
            else row.update({ ...entry, removed: action === 'delete' ? now : undefined })
            changed++
          }
        }
        row.continue()
      }
      tx.oncomplete = () => {
        if (!changed && action !== 'list') reject(new Error('本机草稿已变化，请刷新'))
        else resolve([...rows.values()])
      }
      tx.onabort = () => reject(tx.error || new Error('本机草稿已变化，请刷新后重试'))
    })
  } finally {
    db.close()
  }
}
