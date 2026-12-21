import { ensure, type foreground, type PhoneAppContext } from './android-app'
import { UsbError, type UsbReply } from './android-usb-types'

interface Evidence {
  account: string
  epoch: number
  id: string
  revision: string
  device: string
  event: string
  digest: string
}

const verified = '已核对接手手机的显示回执。预览不会代发评论，请在原通知登记实际回复结果。'
const unknown = '未确认显示回执。请保留原手机预览，刷新后只核对回执，不要重传回复。'

async function observation(ctx: PhoneAppContext, path: string, evidence: Evidence, action: 'reply_probe' | 'reply_receipt') {
  const dispatch = ctx.caller.dispatch

  if (!dispatch) {throw new UsbError(unknown)}
  ctx.check()

  const result = await dispatch({method:'POST', profile:ctx.profile, path, body:{...evidence,action},timeoutMs:5000}, 'local')
    .catch(() => null)

  ctx.check()

  return result as {state?: string; topic?: string; title?: string} | null
}

export async function saveReplyReceipt(ctx: PhoneAppContext, path: string, evidence: Evidence): Promise<UsbReply> {
  const saved = await observation(ctx, path, evidence, 'reply_receipt')
  // The first write may have committed despite an IPC timeout. Never issue a second one.
  const confirmed = saved?.state === 'displayed' || (await observation(ctx,path,evidence,'reply_probe'))?.state === 'displayed'

  return {kind:'reference',message:confirmed ? verified : unknown}
}

export async function checkReplyReceipt(ctx: PhoneAppContext, first: Awaited<ReturnType<typeof foreground>>,
  path: string, evidence: Evidence): Promise<UsbReply> {
  const {confirmDraft} = ctx.caller

  if (!confirmDraft || !/^[a-f0-9]{64}$/.test(evidence.digest)) {throw new UsbError(unknown)}
  const info = await observation(ctx,path,evidence,'reply_probe')

  if (info?.state === 'displayed') {return {kind:'reference',message:verified}}

  if (info?.state !== 'pending' || !info.title || !info.topic ||
    ![info.title,info.topic].every(value => typeof value === 'string' && value.length <= 200 && !/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(value))) {
    throw new UsbError(unknown)
  }

  const accepted = await confirmDraft({phone:ctx.phone.name,title:info.title,topic:info.topic,version:evidence.revision.slice(0,8),
    bytes:0,reply:true,receipt:true,digest:first.app.digest,pin:ctx.trust.digest !== first.app.digest},ctx.signal)

  if (!accepted) {return {kind:'reference',message:'已取消核对，没有重传回复。'}}
  await ensure(ctx,first)
  const latest = await ctx.adb.drafts.inspect(ctx.device,ctx.signal,'reply')

  if (latest.event !== evidence.event || latest.state !== evidence.digest) {throw new UsbError(unknown)}
  await ensure(ctx,first)
  ctx.trust.digest = first.app.digest

  return saveReplyReceipt(ctx,path,evidence)
}
