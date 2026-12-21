import { createHash } from 'node:crypto'
import { setTimeout as delay } from 'node:timers/promises'

import { ensure, foreground, type PhoneAppContext, phoneReview } from './android-app'
import type { Run, UsbTransport } from './android-usb-adb'
import { type DraftChoice, UsbError, type UsbReply } from './android-usb-types'

const channel = 'content://org.operations.inbox.reference/draft'
const unavailable = '请在第 5 或第 6 版「营运收件」里点「在手机预览电脑稿件」，允许接收一次并保持前台。'
const changed = '稿件、主题或手机状态变化，或内容不适合传输。请重新检查待审核稿件。'
const uncertain = '未核对到本次稿件的显示回执，请先查看手机。本次不会自动重发。'
const nonce = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/

export interface DraftReview {
  phone: string
  topic: string
  title: string
  version: string
  bytes: number
  pin: boolean
  digest: string
}

export function draftChoice(raw: unknown): DraftChoice | null {
  if (!raw || typeof raw !== 'object' || Object.keys(raw).length !== 2) {return null}
  const { id, revision } = raw as DraftChoice

  return typeof id === 'string' && /^[a-zA-Z0-9:_-]{1,160}$/.test(id) &&
    typeof revision === 'string' && /^[a-f0-9]{64}$/.test(revision) ? { id, revision } : null
}

export function draftChannel(run: Run) {
  return {
    async feedback(device: UsbTransport, signal: AbortSignal) {
      signal.throwIfAborted()
      const raw = await run(['-t', device.transport, 'exec-out', 'content', 'query', '--user', '0', '--uri', channel + '-feedback'], signal, 512)

      try {
        const value = raw.toString().trim()

        if (value === 'Row: 0 reference=closed') {return null}
        const match = /^Row: 0 reference=mark1\.([a-f0-9-]{36})\.([0-9a-f]{64})\.(0|[1-9]\d{0,4})\.(verify|shorten|tone)$/.exec(value)

        if (!match || !nonce.test(match[1])) {throw new UsbError(changed)}

        return { event: match[1], digest: match[2], line: match[3], reason: match[4] as 'verify' | 'shorten' | 'tone' }
      } finally {raw.fill(0)}
    },
    async inspect(device: UsbTransport, signal: AbortSignal) {
      signal.throwIfAborted()
      const raw = await run(['-t', device.transport, 'exec-out', 'content', 'query', '--user', '0', '--uri', channel], signal, 512)

      try {
        const match = /^Row: 0 reference=draft1\.([a-f0-9-]{36})\.(ready|reading|[a-f0-9]{64})$/.exec(raw.toString().trim())

        if (!match || !nonce.test(match[1])) {throw new UsbError(unavailable)}

        return { event: match[1], state: match[2] }
      } finally {raw.fill(0)}
    },
    async write(device: UsbTransport, signal: AbortSignal, event: string, bytes: Buffer) {
      if (!nonce.test(event)) {throw new UsbError(unavailable)}
      signal.throwIfAborted()

      // No manuscript text in arguments, temporary files or renderer IPC.
      const reply = await run(['-t', device.transport, 'shell', '-T', 'content', 'write', '--user', '0', '--uri',
        channel + '/' + event], signal, 1024, bytes)

      reply.fill(0)
    }
  }
}

function label(value: unknown): value is string {
  return typeof value === 'string' && value.length > 0 && value.length <= 200 &&
    !/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u.test(value)
}

async function deliver(ctx: PhoneAppContext, first: Awaited<ReturnType<typeof foreground>>, event: string, text: string) {
  const { adb, device, signal } = ctx
  const digest = createHash('sha256').update(text).digest('hex')
  const bytes = Buffer.from(digest + '\n' + text)

  try {
    await adb.drafts.write(device, signal, event, bytes)
  } catch {
    // A broken transport can lose the response after display. Only read the receipt below.
    signal.throwIfAborted()
  } finally {bytes.fill(0)}

  try {
    await ensure(ctx, first)

    for (let i = 0; i < 4; i++) {
      ctx.check()
      const latest = await adb.drafts.inspect(device, signal)

      if (latest.event !== event) {break}

      if (latest.state === digest) {
        await ensure(ctx, first)

        return digest
      }

      if (latest.state !== 'reading') {break}
      await delay(120, undefined, { signal })
    }
  } catch {
    throw new UsbError(uncertain)
  }

  throw new UsbError(uncertain)
}

export async function showDraft(ctx: PhoneAppContext, choice: DraftChoice): Promise<UsbReply> {
  const { caller, device, adb, signal, scope, profile, phone } = ctx
  const { confirmDraft, dispatch } = caller

  if (!confirmDraft || !dispatch) {throw new UsbError(unavailable)}
  const first = await foreground(ctx)

  if (first.app.package !== 'org.operations.inbox' || !['5', '6'].includes(first.app.version)) {throw new UsbError(unavailable)}
  const initial = await adb.drafts.inspect(device, signal)

  if (initial.state !== 'ready') {throw new UsbError(unavailable)}

  const query = new URLSearchParams({ business_id: scope.business, topic_id: scope.topic })

  const fields = { ...choice, account: scope.account, epoch: scope.epoch, event: initial.event,
    device: ctx.registry.deviceAlias(profile, device.serial, 'draft:preview') }

  const request = async (action: 'prepare' | 'read', review?: string) => {
    ctx.check()

    const result = await dispatch({ method: 'POST', profile, path: '/api/plugins/operations/workspaces/phone-draft?' + query,
      body: { ...fields, action, ...(review ? { review } : {}) }, timeoutMs: 5000 }, 'local').catch(() => null)

    ctx.check()

    if (!result || typeof result !== 'object') {throw new UsbError(changed)}

    return result as Record<string, unknown>
  }

  const info = await request('prepare')
  const review = phoneReview(info.review)

  if (!label(info.title) || !label(info.topic) || typeof info.bytes !== 'number' ||
    !Number.isSafeInteger(info.bytes) || info.bytes < 3 || info.bytes > 24576) {throw new UsbError(changed)}

  const approved = await confirmDraft({ title: info.title, topic: info.topic, bytes: info.bytes, phone: phone.name,
    version: choice.revision.slice(0, 8),
    digest: first.app.digest, pin: first.app.digest !== ctx.trust.digest }, signal)

  if (!approved) {return { kind: 'reference', message: '已取消，未发送稿件。' }}
  await ensure(ctx, first)
  ctx.trust.digest = first.app.digest
  const again = await adb.drafts.inspect(device, signal)

  if (again.event !== initial.event || again.state !== 'ready') {throw new UsbError(unavailable)}
  const draft = await request('read', review)

  if (draft.title !== info.title || typeof draft.body !== 'string' || !draft.body.trim()) {throw new UsbError(changed)}
  const text = info.title + '\n' + draft.body

  if (Buffer.byteLength(text) !== info.bytes) {throw new UsbError(changed)}
  // The local read may have waited for a lock while the foreground app changed.
  await ensure(ctx, first)
  const digest = await deliver(ctx, first, initial.event, text)

  if (first.app.version === '6') {
    ctx.trust.draft = { scope, fields, first, digest, review, lines: draft.body.split('\n').length }

    return { kind: 'reference', feedback: 'ready', message: '已在手机显示标题和正文，90 秒后清空。可在手机标记一处修改建议。' }
  }

  return { kind: 'reference', message: '已在手机显示标题和正文，90 秒后清空。没有审核或发布。' }
}
