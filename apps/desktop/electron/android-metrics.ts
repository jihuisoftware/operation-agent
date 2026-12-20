import { ensure, foreground, type PhoneAppContext } from './android-app'
import { UsbError, type UsbReply } from './android-usb-types'

export interface PhoneCounts {
  event: string
  note: string
  shared_ms: number
  observed_ms: number | null
  age_ms: number
  counts: Partial<Record<'likes' | 'saves' | 'comments', number>>
}

export interface MetricsReview {
  phone: string
  digest: string
  pin: boolean
  saving?: { topic: string; principal: string; sample: PhoneCounts }
}

const invalid = '没有可核对的作品计数。请在手机上允许分享，保持收件应用在前台，并确认两端时钟一致。'
const cancelled = { kind: 'reference' as const, message: '已取消，未保存手机读数。' }
const pattern = /^Row: 0 reference=m1\.([a-f0-9-]{36})\.([a-f0-9]{24})\.(\d{13})\.(x|\d{12,13})\.(x|0|[1-9]\d{0,14})\.(x|0|[1-9]\d{0,14})\.(x|0|[1-9]\d{0,14})\.(\d{1,6})$/

export function parseMetrics(value: string): PhoneCounts {
  const match = pattern.exec(value)

  if (!match || !/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(match[1])) {
    throw new UsbError(invalid)
  }

  const [, event, note, wall, captured, likes, saves, comments, elapsed] = match
  const shared_ms = Number(wall)
  const age_ms = Number(elapsed)
  const observed_ms = captured === 'x' ? null : Number(captured)

  if (age_ms > 300000 || Math.abs(Date.now() - shared_ms - age_ms) > 30000 ||
    (observed_ms !== null && (observed_ms < 946684800000 || observed_ms > shared_ms))) {
    throw new UsbError(invalid)
  }

  const counts = Object.fromEntries(Object.entries({ likes, saves, comments })
    .filter(([, count]) => count !== 'x').map(([key, count]) => [key, Number(count)]))

  if (!Object.keys(counts).length) { throw new UsbError(invalid) }

  return { event, note, shared_ms, observed_ms, counts, age_ms }
}

interface Target { topic: string; principal: string; binding: string }

function valid(value: Target | null): value is Target {
  return Boolean(value && typeof value.topic === 'string' && value.topic.length <= 160 && !/[\r\n]/.test(value.topic) &&
    /^[a-zA-Z0-9_-]{1,80}$/.test(value.principal) && /^[0-9a-f]{64}$/.test(value.binding))
}

export async function phoneMetrics(ctx: PhoneAppContext): Promise<UsbReply> {
  const { caller, scope, device, signal, profile, adb, phone } = ctx
  const { dispatch, confirmMetrics } = caller

  if (!dispatch || !confirmMetrics) { throw new UsbError(invalid) }
  const initial = await foreground(ctx)

  if (initial.app.package !== 'org.operations.inbox' || !['3', '4'].includes(initial.app.version)) {
    throw new UsbError('请在手机前台打开第 3 或第 4 版「营运收件」并允许核对作品计数。')
  }

  const review = { phone: phone.name, digest: initial.app.digest, pin: ctx.trust.digest !== initial.app.digest }

  if (!await confirmMetrics(review, signal)) { return cancelled }
  await ensure(ctx, initial)
  ctx.trust.digest = initial.app.digest
  const first = await adb.lessons.metrics(device, signal)
  await ensure(ctx, initial)

  const base = { account: scope.account, epoch: scope.epoch, note: first.note, event: first.event,
    device: ctx.registry.deviceAlias(profile, device.serial, 'metrics:' + scope.topic) }

  const path = '/api/plugins/operations/workspaces/phone-metrics?' + new URLSearchParams({
    business_id: scope.business, topic_id: scope.topic
  })

  const post = async (body: { action: string } & Record<string, unknown>) => {
    ctx.check()
    const result = await dispatch({ path, method: 'POST', profile, body: { ...base, ...body }, timeoutMs: 5000 }, 'local')
    ctx.check()

    return result
  }

  const target = await post({ action: 'prepare' }).catch(() => null) as Target | null

  if (!valid(target)) { throw new UsbError('请核对当前主题中唯一的已发布原帖、发布账号与数据分析开关。未保存手机读数。') }
  const saving = { topic: target.topic, principal: target.principal, sample: first }

  if (!await confirmMetrics({ ...review, pin: false, saving }, signal)) { return cancelled }
  await ensure(ctx, initial)
  const next = await adb.lessons.metrics(device, signal)
  await ensure(ctx, initial)

  if (next.age_ms < first.age_ms || JSON.stringify({ ...next, age_ms: first.age_ms }) !== JSON.stringify(first)) {
    throw new UsbError('手机分享已变化，请重新确认。')
  }

  const result = await post({ action: 'receive', binding: target.binding, ...next }).catch(() => null) as { state: string } | null

  if (result?.state === 'withdrawn') { return { kind: 'reference', message: '这条读数已撤回，不能重复登记。' } }

  if (result?.state !== 'saved') { throw new UsbError('未能确认保存结果，请先在原发布记录中核对手机分享。') }

  return { kind: 'reference', message: '已保存手机分享。请在原发布记录中对照网页读数，计数不会相加。' }
}
