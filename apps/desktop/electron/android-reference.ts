import { ensure, foreground, type PhoneAppContext } from './android-app'
import { phoneShareApi, shareMessage } from './android-share-api'
import { UsbError, type UsbReply } from './android-usb-types'

export interface ReferenceReview {
  compare?: boolean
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

async function referenceAccount(api: ReturnType<typeof phoneShareApi>) {
  const account = await api.prepare() as { principal: string; version: number; numbered?: boolean } | null

  if (!account || !Number.isSafeInteger(account.version) || !/^[A-Za-z0-9_-]{1,80}$/.test(account.principal) ||
    (account.numbered !== undefined && account.numbered !== true)) {
    throw new UsbError(unavailable)
  }

  return account
}

function sameReference(first: Awaited<ReturnType<PhoneAppContext['adb']['lessons']['reference']>>, latest: typeof first) {
  return first.event === latest.event && first.post === latest.post && first.comment === latest.comment &&
    first.principal === latest.principal && first.reply_digest === latest.reply_digest
}

export async function phoneReference(ctx: PhoneAppContext): Promise<UsbReply> {
  const { caller, device, signal, profile, adb, phone } = ctx
  const { dispatch, confirmReference } = caller

  if (!dispatch || !confirmReference) { throw new UsbError(unavailable) }
  const api = phoneShareApi(ctx, dispatch, 'comment')

  const initial = await foreground(ctx)

  if (initial.app.package !== 'org.operations.inbox' || !['1', '2', '3', '4', '5', '6', '7', '8', '9'].includes(initial.app.version)) {
    throw new UsbError('请在手机前台打开兼容的「营运收件」，再选择读取本条线索。')
  }

  const account = await referenceAccount(api)

  const review = { phone: phone.name, principal: account.principal, digest: initial.app.digest,
    pin: ctx.trust.digest !== initial.app.digest }

  if (!await confirmReference(review, signal)) { return cancelled }
  await ensure(ctx, initial)
  ctx.trust.digest = initial.app.digest
  const first = await adb.lessons.reference(device, signal)
  await ensure(ctx, initial)

  if (first.principal !== account.principal) { throw new UsbError('收件账号与网页登录账号不符，未登记。') }

  const key = ctx.registry.deviceAlias(profile, device.serial, 'inbox:xhs:reply')
  const payload = {...first,device:key,version:account.version}
  const compare = Boolean(first.reply_digest)

  if (compare && initial.app.version !== '9') {
    throw new UsbError('核对实际回复需要第 9 版「营运收件」与配套后台。')
  }

  const check = compare ? await api.reviewReply(payload).catch(() => {
    throw new UsbError('未能核对接手记录。请检查原手机、账号和评论编号，并确认后台支持实际回复核对。')
  }) : undefined

  if (!await confirmReference({ ...review, pin: false, post: first.post, comment: first.comment, compare }, signal)) {
    return compare ? {kind:'reference',message:'已取消，未请求网页核对。'} : cancelled
  }

  await ensure(ctx, initial)
  const latest = await adb.lessons.reference(device, signal)
  await ensure(ctx, initial)

  if (!sameReference(first, latest)) {
    throw new UsbError('手机线索已变化或停止共享，请重新核对。')
  }

  if (check) {
    const messages = {accepted:'网页只读核对请求已登记。请在原通知刷新结果，未找到时不要重发。',withdrawn:results.withdrawn}
    const message = await api.receive({...payload,check}, messages, reply => shareMessage(reply,messages,true))

    if (!message) {throw new UsbError('核对请求未确认，请刷新原通知，不要重复发送。')}

    return {kind:'reference',message}
  }

  // Older services only returned a state, including on receipt recovery.
  const message = await api.receive(payload, results,
    reply => shareMessage(reply, results, account.numbered === true))

  if (!message) { throw new UsbError('登记结果未确认，请先在消息处理页查看手机线索。') }

  return { kind: 'reference', message }
}
