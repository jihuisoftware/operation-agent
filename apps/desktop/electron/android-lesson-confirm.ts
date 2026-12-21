import { createHash } from 'node:crypto'
import { open } from 'node:fs/promises'

import { type BrowserWindow, dialog } from 'electron'

import type { ArticleReview } from './android-article'
import type { DraftReview } from './android-draft'
import type { MarkReview } from './android-draft-feedback'
import type { LessonReview } from './android-lesson'
import { lab } from './android-lesson-adb'
import type { MetricsReview } from './android-metrics'
import type { ReferenceReview } from './android-reference'
import { UsbError } from './android-usb-types'

const labels = { status: '查看教学进度', bind: '关联当前应用', sample: '采集第二次示范',
  boardPhone: '存入手机练习板', boardWeb: '存入网页练习板', boardReceipt: '核对手机存卡回执', boardCancel: '取消本次领取',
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
  if (review.operation === 'boardCancel') {
    return review.card + '\n本机尚未发放存卡许可。取消后，原领取失效，网页和手机可以重新选择保存位置。此次不会读写手机上的练习卡。'
  }

  if (review.operation === 'boardReceipt') { return '仅读取手机已保存的练习卡回执，不会再次存卡。' }

  if (review.card) {
    return review.card + '\n仅限本地教学场，离线保存一次。网页和手机共用一次机会，不访问或发布到对应网站。'
  }

  if (review.operation === 'recheck') { return '只核对前台应用的基础安装包、版本和来源，不读取应用内容。' }

  if (review.operation === 'discard') {
    return '仅移除当前手机、平台和主题下的教学记录。未核对的试跑将无法再核对。存卡记录会保留，请先处理未完成的领取或回执。'
  }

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
    buttons: [review.operation === 'boardCancel' ? '保留领取' : '取消', label], defaultId: 0, cancelId: 0, noLink: true
  })

  if (response.response !== 1 || signal.aborted) { return false }

  if (!review.pin) { return true }

  return verifyApk(win, '营运教学场', app?.digest, signal)
}

async function verifyApk(win: BrowserWindow, name: string, digest: string | undefined, signal: AbortSignal) {
  const selected = await dialog.showOpenDialog(win, {
    title: '选择本次自行构建的' + name + ' APK', properties: ['openFile'], filters: [{ name: name + ' APK', extensions: ['apk'] }]
  })

  if (selected.canceled || !selected.filePaths[0] || signal.aborted) { return false }

  if (!digest || !await matchesApk(selected.filePaths[0], digest)) {
    throw new UsbError('本地 APK 与手机基础安装包不一致，已停止操作。')
  }

  return !signal.aborted
}

export async function confirmMark(win: BrowserWindow, profile: string, review: MarkReview, signal: AbortSignal) {
  const result = await dialog.showMessageBox(win, {
    signal, type: 'question', title: '手机修改建议', message: '将这条建议记录到电脑上的原稿？',
    detail: [
      review.phone + ' · 配置 ' + profile + ' · 稿件版本 ' + review.version,
      review.where + ' · ' + review.reason,
      '仅记录位置和修改建议。这一版将等待人工审核，不会改写正文、排期或发布。'
    ].join('\n'),
    buttons: ['取消', '记录建议'], defaultId: 0, cancelId: 0, noLink: true
  })

  return result.response === 1 && !signal.aborted
}

export async function confirmDraft(win: BrowserWindow, profile: string, review: DraftReview, signal: AbortSignal) {
  const result = await dialog.showMessageBox(win, {
    signal, type: 'question', title: review.reply ? '手机预览评论回复' : review.platform ? '人工试运营' : '手机预览稿件',
    message: review.receipt ? '核对此前传送的回复是否已在原手机显示？' : review.reply ? '将已审核的回复文字传到接手手机预览一次？' :
      review.platform ? '将样稿交给这部手机，由你选择分享应用？' : '把这篇稿件的标题和正文传到手机？',
    detail: [
      review.phone + ' · 配置 ' + profile + ' · ' + review.topic,
      ...(review.platform ? ['试运营平台 · ' + review.platform, '请在手机确认目标应用及账号。接收应用可能保留或直接发送全文。交接后电脑会阻止重复传送。'] : []),
      (review.reply ? '回复对象 · ' : '标题 · ') + review.title,
      '稿件版本 · ' + review.version,
      review.receipt ? '只核对接收编号和内容摘要，不会重新传送文字，也不会在平台发送回复。' :
        '将传输 ' + review.bytes + ' 字节的纯文字，不含图片、资料来源或内部备注。',
      review.platform ? '交给手机后不能远程撤回。请核对是否允许这部手机接收并转交样稿。' :
        '请确认这是可信的手机，稿件可以在该设备查看。预览失焦或 90 秒后清空，不会审核、发布或评论。',
      ...(review.pin ? ['下一步请选择与手机一致的可信「营运收件」APK。'] : [])
    ].join('\n'),
    buttons: ['取消', review.receipt ? '核对显示回执' : review.platform ? '交给手机一次' : '仅预览一次'], defaultId: 0, cancelId: 0, noLink: true
  })

  if (result.response !== 1 || signal.aborted) {return false}

  return !review.pin || verifyApk(win, '营运收件', review.digest, signal)
}

export async function confirmArticle(win: BrowserWindow, profile: string, review: ArticleReview, signal: AbortSignal) {
  const result = await dialog.showMessageBox(win, {
    signal, type: 'question', title: '手机公开文章',
    message: review.saving ? '将这条手机线索关联到当前主题？' : '核对手机主动分享的公开文章？',
    detail: [
      review.phone + ' · 配置 ' + profile + ' · ' + review.topic,
      review.origin + '/' + review.route + '/作品编号',
      review.saving ? '请在手机确认网址。电脑只保存摘要，优先关联已保存的同址资料。未匹配时可在 24 小时内关联后续确认入库的原文。不会打开链接或代你发布。'
        : '只向「营运收件」读取本条网址摘要、路径类型和本次编号，不读取文章正文。',
      ...(review.pin ? ['请在下一步选择可信的本地「营运收件」APK，以核对安装包。'] : [])
    ].join('\n'),
    buttons: ['取消', review.saving ? '确认登记' : '核对一次'], defaultId: 0, cancelId: 0, noLink: true
  })

  if (result.response !== 1 || signal.aborted) {return false}

  return !review.pin || verifyApk(win, '营运收件', review.digest, signal)
}

export async function confirmMetrics(win: BrowserWindow, profile: string, review: MetricsReview, signal: AbortSignal) {
  const target = review.saving
  const sample = target?.sample

  const details = target && sample ? [
    target.topic + ' · 发布账号 ' + target.principal, '笔记 ' + sample.note,
    '点赞 ' + (sample.counts.likes ?? '未提供') + ' · 收藏 ' + (sample.counts.saves ?? '未提供') + ' · 评论 ' + (sample.counts.comments ?? '未提供'),
    '采样时间 ' + (sample.observed_ms ? new Date(sample.observed_ms).toLocaleString('zh-CN') : '未注明'),
    '手机接收时间 ' + new Date(sample.shared_ms).toLocaleString('zh-CN'),
    '分享文本未经平台验证。仅保存在本地原帖记录，供人工对照，不计入网页统计。'
  ] : ['仅读取「营运收件」本次展示的作品编号、计数、时间和事件编号。不会打开链接、读取通知栏或发送内容。']

  const result = await dialog.showMessageBox(win, {
    signal, type: 'question', title: '手机分享计数',
    message: target ? '保存这份手机分享供对照？' : '核对手机展示的作品计数？',
    detail: [review.phone + ' · 配置 ' + profile, ...details,
      ...(review.pin ? ['需选择与手机一致的可信收件 APK。'] : [])].join('\n'),
    buttons: ['取消', target ? '确认保存' : '读取一次'], defaultId: 0, cancelId: 0, noLink: true
  })

  if (result.response !== 1 || signal.aborted) { return false }

  return !review.pin || verifyApk(win, '营运收件', review.digest, signal)
}

export async function confirmReference(win: BrowserWindow, profile: string, review: ReferenceReview, signal: AbortSignal) {
  const saving = Boolean(review.post)

  const response = await dialog.showMessageBox(win, {
    signal, type: 'question', title: '小红书公开评论',
    message: review.compare ? '用手机提供的摘要只读核对已发出的回复？' : saving ? '将这条线索登记到电脑？' : '读取手机上主动展示的收件线索？',
    detail: [
      review.phone + ' · 配置 ' + profile, '收件账号 ' + review.principal,
      ...(saving ? ['笔记编号 ' + review.post, '评论编号 ' + (review.comment || '未提供，需人工核对'),
        review.compare ? '将在网页打开原通知，用摘要核对本账号的回复。匹配后办结，无法确认时继续由手机接手。不会发送评论。' :
          '编号将保存在本地业务库。手机提供的线索不会触发回复或代替网页原通知。']
        : ['仅读取「营运收件」中本次展示的编号和可选的已发回复摘要，不读取通知栏、正文或私信。']),
      ...(review.pin ? ['请在下一步选择可信的本地「营运收件」APK，以核对安装包。'] : [])
    ].join('\n'),
    buttons: ['取消', review.compare ? '确认只读核对' : saving ? '登记线索' : '读取一次'], defaultId: 0, cancelId: 0, noLink: true
  })

  if (response.response !== 1 || signal.aborted) { return false }

  return !review.pin || verifyApk(win, '营运收件', review.digest, signal)
}
