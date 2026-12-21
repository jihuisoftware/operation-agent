import { createHash } from 'node:crypto'

import { ensure, foreground, type PhoneAppContext } from './android-app'
import { supportsInbox } from './android-inbox-version'
import { phoneShareApi, shareMessage } from './android-share-api'
import { UsbError, type UsbReply } from './android-usb-types'

export interface ArticleReview {
  phone: string
  origin: string
  route: string
  topic: string
  digest: string
  pin: boolean
  saving: boolean
}

interface Binding {
  origin: string
  topic: string
  route: string
  binding: string
}

const results = {
  full: '本次未登记。已保留 100 条手机文章线索，请在「来源素材库」清理过期线索或撤回单条记录后再分享。',
  linked: '已在资料库关联同一网址的公开文章。未核对手机上的正文。',
  waiting: '已保留手机网址摘要。请在 24 小时内从同一网站确认保存对应文章。',
  unavailable: '线索已登记，关联的网页资料暂不可用。请在资料库核对。',
  withdrawn: '该线索已撤回，不再登记。'
}

const cancelled = { kind: 'reference' as const, message: '已取消，未登记手机文章。' }
const unavailable = '请先选中当前主题并验证网站的搜索与正文规则，确认资料采集已开启。'

// Validate both the backend's binding and the independent phone receipt.
export function articleProtocol(value: unknown) {
  if (typeof value !== 'string') { return }
  const parts = value.split('/')
  const localized = /^(?:zh|zh-CN|zh-TW|zh-Hans|zh-Hant|ja|ja-JP|ko|ko-KR|en|en-US|en-GB|fr|de|es|pt|pt-BR|it)$/.test(parts[0])

  if (localized) { parts.shift() }
  const site = /^(?:community|forum|blog|library|resources|help-center|knowledge-base)$/.test(parts[0])

  if (site) { parts.shift() }

  if (parts.length !== 1) { return }

  if (/^(?:article|post|item|note|story|docs|p)$/.test(parts[0])) {
    if (site) { return 'a3' }

    return localized ? 'a2' : 'a1'
  }

  if (/^(?:articles|posts|notes|stories|docs|guides|topics|questions|discussions|tutorials)$/.test(parts[0])) { return 'a3' }
}

function valid(value: Binding | null): value is Binding {
  return Boolean(value && typeof value.topic === 'string' && value.topic.length <= 160 &&
    !/[\r\n]/.test(value.topic) && /^https:\/\/[a-z0-9.-]+$/.test(value.origin) &&
    articleProtocol(value.route) && /^[0-9a-f]{64}$/.test(value.binding))
}

export async function phoneArticle(ctx: PhoneAppContext, site: string): Promise<UsbReply> {
  const { caller, device, signal, profile, adb, phone } = ctx
  const { dispatch, confirmArticle } = caller

  if (!dispatch || !confirmArticle) {throw new UsbError(unavailable)}
  const initial = await foreground(ctx)

  if (!supportsInbox(initial.app, 2)) {
    throw new UsbError('请把单个公开文章网址分享给第 2 至 10 版「营运收件」，并保持该应用在前台。')
  }

  const api = phoneShareApi(ctx, dispatch, 'article', { site })
  const binding = await api.prepare() as Binding | null

  if (!valid(binding)) {throw new UsbError(unavailable)}

  const protocol = articleProtocol(binding.route)

  if (protocol === 'a3' && !supportsInbox(initial.app, 10)) {
    throw new UsbError('栏目文章需要第 10 版「营运收件」。')
  }

  if (protocol === 'a2' && !supportsInbox(initial.app, 4)) {
    throw new UsbError('带语言目录的文章需要第 4 至 10 版「营运收件」。')
  }

  const review = { phone: phone.name, origin: binding.origin, route: binding.route, topic: binding.topic, digest: initial.app.digest,
    pin: ctx.trust.digest !== initial.app.digest, saving: false }

  if (!await confirmArticle(review, signal)) {return cancelled}
  await ensure(ctx, initial)
  ctx.trust.digest = initial.app.digest
  const first = await adb.lessons.article(device, signal)
  await ensure(ctx, initial)

  if (first.route !== binding.route || first.origin !== createHash('sha256').update(binding.origin).digest('hex')) {
    throw new UsbError('手机分享的网站或路径类型与所选正文规则不一致。')
  }

  if (!await confirmArticle({ ...review, pin: false, saving: true }, signal)) {return cancelled}
  await ensure(ctx, initial)
  const again = await adb.lessons.article(device, signal)
  await ensure(ctx, initial)

  if (again.event !== first.event || again.origin !== first.origin || again.address !== first.address || again.route !== first.route) {
    throw new UsbError('手机共享已变化，请重新确认。')
  }

  const alias = ctx.registry.deviceAlias(profile, device.serial, 'article:' + site)

  // Direct responses can predate numbering. Receipt lookup must identify the existing record.
  const message = await api.receive({ ...first, binding: binding.binding, device: alias }, results,
    (reply, lookup) => shareMessage(reply, results, lookup))

  if (!message) {
    throw new UsbError('无法确认是否已登记，请先在来源素材库核对手机文章线索。')
  }

  return { kind: 'reference', message }
}
