import { ensure, foreground, type PhoneAppContext } from './android-app'
import { phoneShareApi, shareMessage } from './android-share-api'
import { UsbError, type UsbReply } from './android-usb-types'

export interface ReferenceReview {
  phone: string
  principal: string
  digest: string
  pin: boolean
  post?: string
  comment?: string
}

const results = {
  linked: '已关联网页原通知。可在消息处理页查看两个来源，不会另发回复。',
  waiting: '已收下手机线索，等待网页接收对应的评论通知。',
  manual: '缺少评论编号，已放入手机线索列表，请人工核对。',
  conflict: '笔记编号与网页原通知不符，已单独保留，请人工核对。',
  withdrawn: '这条手机线索已撤回。'
}

const unavailable = '无法核对当前账号或收件范围。请在运营计划开启小红书评论收件，并在运营平台重新检查登录。'
const cancelled = { kind: 'reference' as const, message: '已取消，未登记手机线索。' }

export async function phoneReference(ctx: PhoneAppContext): Promise<UsbReply> {
  const { caller, device, signal, profile, adb, phone } = ctx
  const { dispatch, confirmReference } = caller

  if (!dispatch || !confirmReference) { throw new UsbError(unavailable) }
  const api = phoneShareApi(ctx, dispatch, 'comment')

  const initial = await foreground(ctx)

  if (initial.app.package !== 'org.operations.inbox' || !['1', '2', '3', '4', '5', '6', '7', '8'].includes(initial.app.version)) {
    throw new UsbError('请在手机前台打开兼容的「营运收件」，再选择读取本条线索。')
  }

  const account = await api.prepare() as { principal: string; version: number; numbered?: boolean } | null

  if (!account || !Number.isSafeInteger(account.version) || !/^[A-Za-z0-9_-]{1,80}$/.test(account.principal) ||
    (account.numbered !== undefined && account.numbered !== true)) {
    throw new UsbError(unavailable)
  }

  const review = { phone: phone.name, principal: account.principal, digest: initial.app.digest,
    pin: ctx.trust.digest !== initial.app.digest }

  if (!await confirmReference(review, signal)) { return cancelled }
  await ensure(ctx, initial)
  ctx.trust.digest = initial.app.digest
  const first = await adb.lessons.reference(device, signal)
  await ensure(ctx, initial)

  if (first.principal !== account.principal) { throw new UsbError('收件账号与网页登录账号不符，未登记。') }

  if (!await confirmReference({ ...review, pin: false, post: first.post, comment: first.comment }, signal)) { return cancelled }
  await ensure(ctx, initial)
  const latest = await adb.lessons.reference(device, signal)
  await ensure(ctx, initial)

  if (latest.event !== first.event || latest.post !== first.post || latest.comment !== first.comment ||
    latest.principal !== first.principal) { throw new UsbError('手机线索已变化或停止共享，请重新核对。') }

  const key = ctx.registry.deviceAlias(profile, device.serial, 'inbox:xhs:reply')

  // Older services only returned a state, including on receipt recovery.
  const message = await api.receive({ ...first, device: key, version: account.version }, results,
    reply => shareMessage(reply, results, account.numbered === true))

  if (!message) { throw new UsbError('登记结果未确认，请先在消息处理页查看手机线索。') }

  return { kind: 'reference', message }
}
