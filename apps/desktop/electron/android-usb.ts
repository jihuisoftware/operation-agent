import path from 'node:path'

import { app, BrowserWindow, dialog, ipcMain, type IpcMainInvokeEvent, powerMonitor, type WebContents } from 'electron'

import { androidBindings } from './android-bindings'
import type { DeviceDispatch } from './android-control'
import type { ExportReview } from './android-export'
import { confirmArticle, confirmDraft, confirmLesson, confirmMark, confirmMetrics, confirmReference } from './android-lesson-confirm'
import { createUsbSession, usbRequest } from './android-usb-session'
import type { UsbReply, UsbRequest } from './android-usb-types'
import type { WindowConnectionRoute } from './window-connection-route'

const registry = androidBindings(() => path.join(app.getPath('userData'), 'android-bindings.json'))
const sessions = createUsbSession(undefined, Date.now, registry)
const confirmedLocal = new WeakMap<WebContents, symbol>()
const localIdentities = new Map<string, symbol>()
const watched = new WeakSet<WebContents>()

interface UsbHost {
  dispatch?: DeviceDispatch
  rendererUrl: string
  chatWindow: (win: BrowserWindow) => boolean
  route: (id: number) => WindowConnectionRoute | null
}

export function rememberUsbDial(sender: WebContents | undefined, profile: string, mode: unknown) {
  if (!sender || sender.isDestroyed()) { return }

  if (mode !== 'local') {
    sessions.revoke(sender.id)
    confirmedLocal.delete(sender)

    return
  }

  const identity = localIdentities.get(profile) ?? Symbol()

  if (identity !== confirmedLocal.get(sender)) { sessions.revoke(sender.id) }
  localIdentities.set(profile, identity)
  confirmedLocal.set(sender, identity)
}

export function retireAndroidProfile(profile: string, renamed?: string | null) {
  try {
    if (sessions.retire(profile, renamed)) {
      dialog.showErrorBox('手机传输尚未核对', '配置已变更。请在原手机的下载目录中手动核对 Operations 文件夹，已导出的图片会保留。')
    }
  } catch {
    // The backend has already changed the profile. Do not report that mutation as failed.
    dialog.showErrorBox('无法清理手机登记', '配置已变更，但本机手机登记未能清理。请在手机上撤销调试授权，检查本机数据后再使用原配置名。')
  } finally {
    localIdentities.delete(profile)
  }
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
    !confirmedLocal.has(sender) || confirmedLocal.get(sender) !== localIdentities.get(route.profile)) { return null }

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
        : '仅检查手机连接和 Android 版本，不允许点击、输入或发布。查看画面、预览稿件和导出图片需分别确认。'
    ].join('\n'),
    buttons: ['取消', packageName ? '查看一次' : '只读连接'],
    defaultId: 0, cancelId: 0, noLink: true
  })

  return response.response === 1
}

async function authorize(win: BrowserWindow, profile: string, action: 'pair' | 'forget', label: string, signal: AbortSignal) {
  const pairing = action === 'pair'

  const response = await dialog.showMessageBox(win, {
    signal, type: 'question', title: pairing ? '无线调试配对' : '解除手机绑定',
    message: pairing ? '允许本机 ADB 与这台手机配对？' : '删除当前配置中的设备登记并断开连接？',
    detail: [
      `${label} · 当前配置 ${profile}`,
      pairing ? '请在手机上核对配对地址。系统调试授权可由电脑上的其他工具使用。只在可信局域网中配对自己的手机。'
        : '请先核对试跑和存卡结果。解绑会断开连接、移除本机教学关联和已核对的素材记录。重新配对后无法找回旧教学回执。待核对传输和人工接管会保留。手机文件不会被删除。系统级授权请另在手机「无线调试」中忘记此电脑。'
    ].join('\n'),
    buttons: ['取消', pairing ? '确认配对' : '解除绑定'], defaultId: 0, cancelId: 0, noLink: true
  })

  return response.response === 1
}

async function confirmExport(win: BrowserWindow, profile: string, info: ExportReview, signal: AbortSignal) {
  const response = await dialog.showMessageBox(win, {
    signal, type: 'question', title: '核对手机原图', message: info.existing ? '检查手机上的原副本？' : '仅本次允许将原图保存到手机？',
    detail: [
      `${info.phone} · 当前配置 ${profile}`,
      info.workspace,
      `${info.name} · ${info.size ? info.size + ' 字节 · ' : ''}SHA-256 ${info.digest.slice(0, 12)}`,
      info.location,
      info.existing ? '这台手机已有保存记录。仅核对原路径和图片摘要，不会再次发送、覆盖或删除。' :
        '原图可能含拍摄位置等信息。手机上的其他应用可能读到副本，断开或撤销授权后仍会保留。不会发布或发送给他人。'
    ].join('\n'),
    buttons: ['取消', info.existing ? '仅核对副本' : '保存到手机'], defaultId: 0, cancelId: 0, noLink: true
  })

  return response.response === 1
}

async function confirmResume(win: BrowserWindow, profile: string, name: string, packageName: string, signal: AbortSignal) {
  const response = await dialog.showMessageBox(win, {
    signal, type: 'question', title: '结束手机接管', message: '已核对手机、账号及人工操作结果？',
    detail: [
      `${name} · 当前配置 ${profile} · 前台应用 ${packageName}`,
      '请先退出登录、付款和验证码页面，确认人工操作结果。结束接管后，原账号可继续后续排期。不会重放旧写入。手机将断开，需要时请重新连接。'
    ].join('\n'),
    buttons: ['取消', '结束接管并断开'], defaultId: 0, cancelId: 0, noLink: true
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
      dispatch: host.dispatch,
      confirmDraft: (review, signal) => confirmDraft(win, request.profile, review, signal),
      confirmMark: (review, signal) => confirmMark(win, request.profile, review, signal),
      confirmArticle: (review, signal) => confirmArticle(win, request.profile, review, signal),
      confirmMetrics: (review, signal) => confirmMetrics(win, request.profile, review, signal),
      confirmLesson: (review, signal) => confirmLesson(win, request.profile, review, signal),
      confirmReference: (review, signal) => confirmReference(win, request.profile, review, signal),
      confirmResume: (name, packageName, signal) => confirmResume(win, request.profile, name, packageName, signal),
      confirmExport: (info, signal) => confirmExport(win, request.profile, info, signal),
      notify: ticket => {
        if (trusted(host, event, request, expected) === win) { event.sender.send('hermes:android-usb:revoked', ticket) }
      },
      authorize: (action, label, signal) => authorize(win, request.profile, action, label, signal),
      confirm: (name, signal, packageName) => confirm(win, request.profile, name, signal, packageName)
    }, request)
  })
}
