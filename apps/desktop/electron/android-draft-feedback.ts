import { ensure, type foreground, type PhoneAppContext } from './android-app'
import { supportsInbox } from './android-inbox-version'
import { type DraftChoice, type PhoneScope, UsbError, type UsbReply } from './android-usb-types'

export interface DisplayedDraft {
  scope: PhoneScope
  fields: DraftChoice & { account: string; epoch: number; event: string; device: string }
  first: Awaited<ReturnType<typeof foreground>>
  review: string
  digest: string
  lines: number
}

export interface MarkReview {
  phone: string
  version: string
  where: string
  reason: string
}

const reasons = { verify: '核对事实', shorten: '精简文字', tone: '调整语气' }
const changed = '原稿件、设备或修改建议已变化，请重新核对。'

function matching(ctx: PhoneAppContext, displayed: DisplayedDraft) {
  const { scope, first } = displayed

  return scope.business === ctx.scope.business && scope.topic === ctx.scope.topic &&
    scope.account === ctx.scope.account && scope.epoch === ctx.scope.epoch &&
    supportsInbox(first.app, 6) && first.app.digest === ctx.trust.digest
}

type Mark = NonNullable<Awaited<ReturnType<PhoneAppContext['adb']['drafts']['feedback']>>>

async function recheck(ctx: PhoneAppContext, shown: DisplayedDraft, mark: Mark) {
  await ensure(ctx, shown.first)
  const latest = await ctx.adb.drafts.feedback(ctx.device, ctx.signal)

  if (!latest || latest.event !== mark.event || latest.digest !== mark.digest ||
      latest.line !== mark.line || latest.reason !== mark.reason) {throw new UsbError(changed)}

  await ensure(ctx, shown.first)
}

export async function receiveMark(ctx: PhoneAppContext): Promise<UsbReply> {
  const { device, signal, scope, caller, profile, adb } = ctx
  const { dispatch, confirmMark } = caller
  const shown = ctx.trust.draft

  if (!dispatch || !confirmMark || !shown || !matching(ctx, shown)) {throw new UsbError(changed)}
  await ensure(ctx, shown.first)
  const mark = await adb.drafts.feedback(device, signal)

  if (!mark) {
    return { kind: 'reference', message: '请先在手机点选标题或正文，再选择建议并允许电脑接收。' }
  }

  if (mark.event !== shown.fields.event || mark.digest !== shown.digest || Number(mark.line) > shown.lines) {
    throw new UsbError(changed)
  }

  await ensure(ctx, shown.first)
  const where = mark.line === '0' ? '标题' : '正文第 ' + mark.line + ' 行'

  const approved = await confirmMark({
    phone: ctx.phone.name, version: shown.fields.revision.slice(0, 8), where, reason: reasons[mark.reason]
  }, signal)

  if (!approved) {return { kind: 'reference', message: '已取消，未记录手机修改建议。' }}
  await recheck(ctx, shown, mark)
  const query = new URLSearchParams({ business_id: scope.business, topic_id: scope.topic })
  const path = '/api/plugins/operations/workspaces/phone-draft?' + query

  // A lost response only allows a lookup, never a second save or resend of the draft.
  for (const action of ['feedback', 'feedback_receipt']) {
    ctx.check()

    const result = await dispatch({
      method: 'POST', profile, path, timeoutMs: 5000, body: { ...shown.fields, ...mark, action, review: shown.review }
    }, 'local').catch(() => null)

    ctx.check()

    if (result && typeof result === 'object' && 'state' in result && result.state === 'saved') {
      delete ctx.trust.draft

      return { kind: 'reference', feedback: 'saved', message: '已记录' + where + '的建议。请在「内容作品 → 待审核」中查看。' }
    }
  }

  throw new UsbError('未能确认修改建议是否已保存。请先到「待审核」核对当前版本，不要重复登记。')
}
