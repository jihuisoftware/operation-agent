import { createHash } from 'node:crypto'
import { open } from 'node:fs/promises'

import { type BrowserWindow, dialog } from 'electron'

import type { LessonReview } from './android-lesson'
import { lab } from './android-lesson-adb'
import { UsbError } from './android-usb-types'

const labels = { status: '查看教学进度', bind: '关联当前应用', sample: '采集第二次示范',
  begin: '试跑一次', finish: '仅核对回执', discard: '移除关联和示范' }

const modes = { search: '只搜索', title: '搜索并填入标题', summary: '搜索并填入摘要' }

async function matchesApk(file: string, digest: string) {
  const handle = await open(file, 'r')

  try {
    const stat = await handle.stat()

    if (!stat.isFile() || stat.size < 1 || stat.size > 4 * 1024 * 1024) { return false }
    const hash = createHash('sha256')

    for await (const chunk of handle.createReadStream({ autoClose: false, end: stat.size - 1 })) {
      hash.update(chunk)
    }

    return hash.digest('hex') === digest
  } finally { await handle.close() }
}

function purpose(review: LessonReview) {
  if (review.operation === 'recheck') { return '只核对前台应用的基础安装包、版本和来源，不读取应用内容。' }

  if (review.operation === 'discard') { return '仅移除当前手机、平台和主题下的记录。未核对的试跑将无法再核对。' }

  if (review.app?.package !== lab) { return '只记录关联。尚未核验手机登录账号，不读取应用内容或执行操作。' }

  if (review.operation === 'begin' && review.mode) {
    return '仅在离线教学场内' + modes[review.mode] + '，停在本地，不提交。请确认已在手机上选择相同步骤。'
  }

  return '只读取本次教学场演示账号、样例编号和结果。记录存入本地业务库，不录屏，不发送给模型，不授予平台操作权限。'
}

export async function confirmLesson(win: BrowserWindow, profile: string, review: LessonReview, signal: AbortSignal) {
  const app = review.app
  const label = review.operation === 'recheck' ? '复核应用身份' : labels[review.operation]

  const response = await dialog.showMessageBox(win, {
    signal, type: 'question', title: '手机应用教学', message: label + '？',
    detail: [
      review.phone + ' · 配置 ' + profile, review.origin,
      ...(app ? [app.package + ' · 版本号 ' + app.version, '安装来源 ' + (app.installer === 'null' ? '未知' : app.installer) +
        ' · 基础包 SHA-256 ' + app.digest.slice(0, 12)] : []),
      purpose(review),
      ...(review.pin ? ['本次连接需选择可信的本地教学 APK，与手机安装包逐字节摘要比对。'] : [])
    ].join('\n'),
    buttons: ['取消', label], defaultId: 0, cancelId: 0, noLink: true
  })

  if (response.response !== 1 || signal.aborted) { return false }

  if (!review.pin) { return true }

  const selected = await dialog.showOpenDialog(win, {
    title: '选择本次自行构建的营运教学场 APK', properties: ['openFile'], filters: [{ name: '教学 APK', extensions: ['apk'] }]
  })

  if (selected.canceled || !selected.filePaths[0] || signal.aborted) { return false }

  if (!app || !await matchesApk(selected.filePaths[0], app.digest)) {
    throw new UsbError('本地教学 APK 与手机基础安装包不一致，已停止教学。')
  }

  return !signal.aborted
}
