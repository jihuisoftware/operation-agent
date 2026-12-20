import { type PhoneAppContext, phoneReview } from './android-app'
import type { DeviceDispatch } from './android-control'

const endpoints = {
  article: 'workspaces/phone-articles',
  metrics: 'workspaces/phone-metrics',
  comment: 'messages/phone-observations'
}

export function phoneShareApi(ctx: PhoneAppContext, dispatch: DeviceDispatch, kind: keyof typeof endpoints,
  fields: Record<string, unknown> = {}) {
  const { profile, scope } = ctx
  const query = new URLSearchParams({ business_id: scope.business, topic_id: scope.topic })
  const path = '/api/plugins/operations/' + endpoints[kind] + '?' + query
  const base = { account: scope.account, epoch: scope.epoch }
  let review: string | undefined

  async function post(action: 'prepare' | 'receive' | 'receipt', payload: Record<string, unknown>) {
    const body = { ...payload, ...fields, ...base, action }
    ctx.check()
    const result = await dispatch({ path, method: 'POST', profile, body, timeoutMs: 5000 }, 'local').catch(() => null)
    ctx.check()

    return result
  }

  return {
    async prepare() {
      const result = await post('prepare', {})

      if (result && typeof result === 'object') {
        review = phoneReview('review' in result ? result.review : undefined)
      }

      return result
    },
    async receive<K extends string>(payload: Record<string, unknown>, messages: Record<K, string>,
      format?: (response: { state: K }, lookup: boolean) => string | null) {
      // The write may already have committed. Only the original event can
      // identify it. Do not re-read the phone or issue a second receive.
      for (const action of ['receive', 'receipt'] as const) {
        const reply = await post(action, { ...payload, review: phoneReview(review) })

        if (!reply || typeof reply !== 'object' || !('state' in reply) || typeof reply.state !== 'string' ||
            !Object.hasOwn(messages, reply.state)) { continue }

        if (action === 'receipt' && reply.state === 'full') { return null }

        const result = reply as { state: K }

        return format ? format(result, action === 'receipt') : messages[result.state]
      }

      return null
    }
  }
}
