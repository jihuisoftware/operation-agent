import { type PhoneAppContext, phoneReview } from './android-app'
import type { DeviceDispatch } from './android-control'

const endpoints = {
  article: 'workspaces/phone-articles',
  metrics: 'workspaces/phone-metrics',
  comment: 'messages/phone-observations'
}

interface ShareReceipt<K extends string> {
  state: K
  phone?: number
  sequence?: number
}

export function shareMessage<K extends string>({ state, phone, sequence }: ShareReceipt<K>, messages: Record<K, string>,
  requireNumbers: boolean) {
  if (state === 'withdrawn' || state === 'full') { return messages[state] }

  if (phone === undefined && sequence === undefined && !requireNumbers) { return messages[state] }

  if (!phone || !sequence || !Number.isSafeInteger(phone) || !Number.isSafeInteger(sequence) ||
    phone < 1 || sequence < 1) { return null }

  return `手机 ${phone} · 线索 ${sequence}。${messages[state]}`
}

export function phoneShareApi(ctx: PhoneAppContext, dispatch: DeviceDispatch, kind: keyof typeof endpoints,
  fields: Record<string, unknown> = {}) {
  const { profile, scope } = ctx
  const query = new URLSearchParams({ business_id: scope.business, topic_id: scope.topic })
  const path = '/api/plugins/operations/' + endpoints[kind] + '?' + query
  const base = { account: scope.account, epoch: scope.epoch }
  let review: string | undefined

  async function post(action: 'prepare' | 'receive' | 'receipt' | 'reply_review', payload: Record<string, unknown>) {
    const body = { ...payload, ...fields, ...base, action }
    ctx.check()
    const result = await dispatch({ path, method: 'POST', profile, body, timeoutMs: 5000 }, 'local').catch(() => null)
    ctx.check()

    return result
  }

  return {
    async reviewReply(payload: Record<string, unknown>) {
      const result = await post('reply_review', {...payload,review:phoneReview(review)})

      return phoneReview(result && typeof result === 'object' && 'check' in result ? result.check : undefined)
    },
    async prepare() {
      const result = await post('prepare', {})

      if (result && typeof result === 'object') {
        review = phoneReview('review' in result ? result.review : undefined)
      }

      return result
    },
    async receive<K extends string>(payload: Record<string, unknown>, messages: Record<K, string>,
      format?: (response: ShareReceipt<K>, lookup: boolean) => string | null) {
      // The write may already have committed. Only the original event can
      // identify it. Do not re-read the phone or issue a second receive.
      for (const action of ['receive', 'receipt'] as const) {
        const reply = await post(action, { ...payload, review: phoneReview(review) })

        if (!reply || typeof reply !== 'object' || !('state' in reply) || typeof reply.state !== 'string' ||
            !Object.hasOwn(messages, reply.state)) { continue }

        if (action === 'receipt' && reply.state === 'full') { return null }

        const result = reply as ShareReceipt<K>

        const message = format ? format(result, action === 'receipt') : messages[result.state]

        if (message) { return message }
      }

      return null
    }
  }
}
