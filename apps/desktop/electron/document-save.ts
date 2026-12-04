import { app, dialog, ipcMain, type BrowserWindow, type Event, type WebContents } from 'electron'

const pending = new WeakSet<WebContents>()
const saving = new WeakMap<WebContents, Promise<void>>()
ipcMain.on('hermes:pending-document-save', (event, dirty) => {
  if (dirty === true) pending.add(event.sender)
  else pending.delete(event.sender)
})

// The owning renderer registers the saves synchronously when it receives the event.
// Only app-owned chat windows are passed here; guests never participate in shutdown.
const flush = `(async () => {
  if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
  const saves = []
  window.dispatchEvent(new CustomEvent('hermes-save-documents', {detail: {waitUntil: work => saves.push(work)}}))
  await Promise.all(saves)
})()`

function save(contents: WebContents) {
  const existing = saving.get(contents)
  if (existing) return existing
  const result = contents.executeJavaScript(flush).then(() => {
    pending.delete(contents)
  }).finally(() => saving.delete(contents))
  saving.set(contents, result)
  return result
}

export function holdForDocumentSave(event: Event, windows: Iterable<BrowserWindow>, resume: () => void) {
  const targets = [...windows].filter(win => !win.isDestroyed() && pending.has(win.webContents))
  if (!targets.length) return false
  event.preventDefault()
  void Promise.all(targets.map(win => save(win.webContents))).then(resume, reason => {
    dialog.showErrorBox('草稿保存失败', '请保留窗口，重试保存。\n' + String(reason))
  })
  return true
}

export function holdQuitForDocuments(event: Event, windows: Iterable<BrowserWindow>, activeWork: (event: Event) => boolean) {
  return activeWork(event) || holdForDocumentSave(event, windows, () => app.quit())
}
