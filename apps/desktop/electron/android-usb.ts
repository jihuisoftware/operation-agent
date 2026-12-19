import { app, BrowserWindow, dialog, ipcMain, type IpcMainInvokeEvent, powerMonitor, type WebContents } from 'electron'

import { createUsbSession, usbRequest } from './android-usb-session'
import type { UsbReply, UsbRequest } from './android-usb-types'
import type { WindowConnectionRoute } from './window-connection-route'

const sessions = createUsbSession()
const confirmedLocal = new WeakMap<WebContents, string>()
const watched = new WeakSet<WebContents>()

interface UsbHost {
  rendererUrl: string
  chatWindow: (win: BrowserWindow) => boolean
  route: (id: number) => WindowConnectionRoute | null
}

export function rememberUsbDial(sender: WebContents | undefined, profile: string, mode: unknown) {
  if (!sender || sender.isDestroyed()) { return }

  if (mode !== 'local' || profile !== confirmedLocal.get(sender)) { sessions.revoke(sender.id) }

  if (mode === 'local') { confirmedLocal.set(sender, profile) }
  else { confirmedLocal.delete(sender) }
}

export function dropUsbSession(id: number) {
  sessions.revoke(id)
}

function watch(sender: WebContents) {
  if (watched.has(sender)) { return }
  watched.add(sender)
  const id = sender.id

  const clear = () => {
    confirmedLocal.delete(sender)
    sessions.revoke(id)
  }

  sender.once('destroyed', clear)
  sender.on('render-process-gone', clear)
  sender.on('did-start-navigation', event => {
    if (event.isMainFrame && !event.isSameDocument) { clear() }
  })
}

function trusted(host: UsbHost, event: IpcMainInvokeEvent, request: UsbRequest, expected: URL) {
  const { sender, senderFrame } = event

  if (!senderFrame || sender.isDestroyed() || senderFrame !== sender.mainFrame || sender.getType() !== 'window') { return null }
  const win = BrowserWindow.fromWebContents(sender)

  if (!win || win.isDestroyed() || !host.chatWindow(win)) { return null }

  if (!URL.canParse(senderFrame.url)) { return null }
  const url = new URL(senderFrame.url)

  if (url.protocol !== expected.protocol || url.host !== expected.host || url.pathname !== expected.pathname) { return null }
  const route = host.route(sender.id)

  if (route?.connectionId !== 'local' || !route.profile || route.profile !== request.profile ||
    confirmedLocal.get(sender) !== route.profile) { return null }

  return win
}

async function confirm(win: BrowserWindow, profile: string, name: string, signal: AbortSignal, packageName?: string) {
  const response = await dialog.showMessageBox(win, {
    signal,
    type: 'question',
    title: packageName ? '查看手机画面' : '连接 Android 手机',
    message: packageName ? '仅查看当前应用的一帧画面？' : '允许此窗口只读连接手机？',
    detail: [
      `${name} · 当前配置 ${profile}`,
      packageName ? `前台应用 ${packageName}。请先关闭敏感内容与通知。画面只在本机短暂显示，不保存或发送给模型。`
        : '仅检查手机连接和 Android 版本，不允许点击、输入或发布。查看画面需要另行确认。'
    ].join('\n'),
    buttons: ['取消', packageName ? '查看一次' : '只读连接'],
    defaultId: 0, cancelId: 0, noLink: true
  })

  return response.response === 1
}

export function installAndroidUsb(host: UsbHost) {
  const expected = new URL(host.rendererUrl)
  const expiry = setInterval(sessions.expire, 5000)
  expiry.unref()
  powerMonitor.on('suspend', sessions.reset)
  powerMonitor.on('lock-screen', sessions.reset)
  app.once('before-quit', () => { clearInterval(expiry); sessions.reset() })
  ipcMain.handle('hermes:android-usb', async (event, value): Promise<UsbReply> => {
    const request = usbRequest(value)
    const denied = { kind: 'error' as const, message: '请在当前本地桌面窗口重新打开运营平台。' }

    if (!request) { return denied }
    const win = trusted(host, event, request, expected)

    if (!win) { return denied }
    watch(event.sender)

    const current = () => trusted(host, event, request, expected) === win &&
      (request.action === 'close' || (win.isVisible() && win.isFocused()))

    return sessions.invoke({
      id: event.sender.id, current,
      confirm: (name, signal, packageName) => confirm(win, request.profile, name, signal, packageName)
    }, request)
  })
}
