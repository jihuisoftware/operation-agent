import { atom } from 'nanostores'

import type { Writer } from './controller'

// These belong to the current renderer. A new window starts a new writing session.
export const lastEditor = new Map<string, string>()
export const draftListRevision = atom(0)
const retained = new Map<string, Writer>()
const watched = new Set<Writer>()
const dirty = (writer: Writer) => Boolean(writer.state.get().dirty || writer.state.get().pending)

function report() {
  window.hermesDesktop?.setPendingDocumentSave?.([...watched].some(dirty))
}

function watchDraft(key: string, writer: Writer) {
  retained.set(key, writer)
  watched.add(writer)
  let revision = writer.state.get().draft.revision
  let lastError = ''
  let localChanged = false

  const unsubscribe = writer.state.subscribe(state => {
    report()

    if (!state.draft.revision && state.dirty) {localChanged = true}

    if (state.draft.revision !== revision || (!state.draft.revision && state.error !== lastError)) {
      lastError = state.error
      revision = state.draft.revision
      draftListRevision.set(draftListRevision.get() + 1)
    }
  })

  return async () => {
    try {
      const { draft, pending } = writer.state.get()

      if (draft.revision || draft.origin.content_id || pending) {
        await writer.flush()
      } else if (localChanged) {
        await writer.checkpoint()
        draftListRevision.set(draftListRevision.get() + 1)
      }
    } finally {
      unsubscribe()

      // A quick return may already have mounted this controller again.
      if (retained.get(key) === writer && !mounted.has(writer) && !dirty(writer)) {
        retained.delete(key)
        watched.delete(writer)
        writer.dispose()
      }

      report()
    }
  }
}

const mounted = new Set<Writer>()

export function mountDraft(key: string, writer: Writer) {
  mounted.add(writer)
  const leave = watchDraft(key, writer)

  return () => {
    mounted.delete(writer)
    void leave().catch(() => {
      /* The writer retains its error and the local recovery copy. */
    })
  }
}

export async function retireOffline(key: string) {
  const writer = retained.get(key)

  if (!writer) {return}

  if (mounted.has(writer)) {throw new Error('请先关闭正在编辑的草稿')}
  await writer.retireOffline()
  retained.delete(key)
  watched.delete(writer)
  report()
}

export function cachedDraft(key: string) {
  return retained.get(key)
}

export function* pendingEditors(scopePrefix: string) {
  for (const [key, writer] of retained) {
    if (key.startsWith(scopePrefix) && dirty(writer)) {yield [key, writer.state.get()] as const}
  }
}

window.addEventListener('hermes-save-documents', event => {
  const { waitUntil } = (event as CustomEvent<{ waitUntil: (work: Promise<void>) => void }>).detail

  for (const writer of watched) {if (dirty(writer)) {waitUntil(writer.flush())}}
})
