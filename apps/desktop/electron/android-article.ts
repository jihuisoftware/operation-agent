import { createHash } from 'node:crypto'

import { ensure, foreground, type PhoneAppContext } from './android-app'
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

interface Receipt {
  state: keyof typeof results
  phone?: number
  sequence?: number
}

function numbered({ phone, sequence }: Receipt) {
  return phone && sequence && Number.isSafeInteger(phone) && Number.isSafeInteger(sequence) &&
    phone > 0 && sequence > 0
}

function receiptMessage(result: Receipt) {
  const { state, phone, sequence } = result

  return numbered(result) ? `手机 ${phone} · 线索 ${sequence}。${results[state]}` : results[state]
}

function receipt(value: unknown, lookup: boolean): Receipt | null {
  if (!value || typeof value !== 'object' || !('state' in value) || typeof value.state !== 'string' ||
    !Object.hasOwn(results, value.state)) { return null }

  const result = value as Receipt

  // A legacy receive response may predate numbering. A lookup must prove
  // the existing record, and current capacity says nothing about that write.
  if (lookup && result.state !== 'withdrawn' && (result.state === 'full' || !numbered(result))) { return null }

  return result
}

const cancelled = { kind: 'reference' as const, message: '已取消，未登记手机文章。' }
const unavailable = '请先选中当前主题并验证网站的搜索与正文规则，确认资料采集已开启。'

// Validate both the backend's binding and the independent phone receipt.
export function articleRoute(value: unknown) {
  return typeof value === 'string' &&
    /^(?:(?:zh|zh-CN|zh-TW|zh-Hans|zh-Hant|ja|ja-JP|ko|ko-KR|en|en-US|en-GB|fr|de|es|pt|pt-BR|it)\/)?(?:article|post|item|note|story|docs|p)$/.test(value)
}

function valid(value: Binding | null): value is Binding {
  return Boolean(value && typeof value.topic === 'string' && value.topic.length <= 160 &&
    !/[\r\n]/.test(value.topic) && /^https:\/\/[a-z0-9.-]+$/.test(value.origin) &&
    articleRoute(value.route) && /^[0-9a-f]{64}$/.test(value.binding))
}

export async function phoneArticle(ctx: PhoneAppContext, site: string): Promise<UsbReply> {
  const { caller, device, signal, scope, profile, adb, phone } = ctx
  const { dispatch, confirmArticle } = caller

  if (!dispatch || !confirmArticle) {throw new UsbError(unavailable)}
  const initial = await foreground(ctx)

  if (initial.app.package !== 'org.operations.inbox' || !['2', '3', '4'].includes(initial.app.version)) {
    throw new UsbError('请把单个公开文章网址分享给第 2 至 4 版「营运收件」，并保持该应用在前台。')
  }

  const query = new URLSearchParams({ business_id: scope.business, topic_id: scope.topic })
  const path = '/api/plugins/operations/workspaces/phone-articles?' + query
  const base = { account: scope.account, epoch: scope.epoch, site }

  const post = async (body: { action: string } & Record<string, unknown>) => {
    ctx.check()
    const result = await dispatch({ path, method: 'POST', profile, body, timeoutMs: 5000 }, 'local')
    ctx.check()

    return result
  }

  const binding = await post({ ...base, action: 'prepare' }).catch(() => null) as Binding | null

  if (!valid(binding)) {throw new UsbError(unavailable)}

  if (binding.route.includes('/') && initial.app.version !== '4') {
    throw new UsbError('带语言目录的文章需要第 4 版「营运收件」。')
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

  const share = { ...base, ...first, binding: binding.binding, device: alias }
  let result = receipt(await post({ ...share, action: 'receive' }).catch(() => null), false)

  if (!result) {
    // The original write may already have committed. Only read its local
    // receipt, without asking the phone to share again.
    result = receipt(await post({ ...share, action: 'receipt' }).catch(() => null), true)
  }

  if (!result) {
    throw new UsbError('无法确认是否已登记，请先在来源素材库核对手机文章线索。')
  }

  return { kind: 'reference', message: receiptMessage(result) }
}
