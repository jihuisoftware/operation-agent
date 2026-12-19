import path from 'node:path'

import { app, BrowserWindow, ipcMain, type IpcMainInvokeEvent } from 'electron'

import type { LoginDiagnostic } from './login-diagnostic-data'
import { createLoginLog } from './login-diagnostic-log'

function requireWindow(event: IpcMainInvokeEvent) {
  if (event.senderFrame !== event.sender.mainFrame || event.sender.getType() === 'webview' ||
      !BrowserWindow.fromWebContents(event.sender)) {
    throw new Error('仅桌面主页面可操作登录诊断')
  }
}

export function installLoginDiagnostics(build: string) {
  const log = createLoginLog(path.join(app.getPath('userData'), 'logs'), build)
  ipcMain.handle('hermes:login-diagnostics:record', (event, data: LoginDiagnostic) => {
    requireWindow(event)
    return log.record(data)
  })
  ipcMain.handle('hermes:login-diagnostics:export', (event, ids: string[] | 'all') => {
    requireWindow(event)
    return log.export(ids, app.getPath('desktop'))
  })
}
