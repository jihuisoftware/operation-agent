import { boundedRead } from '../browser-timeouts'
import { observationText, type SiteObservation } from '../site-observation'

import type { LibrarySession } from './lesson-library'
import { checkRow, type ListSample } from './notification-list'
import { path, stale } from './notification-sections'
import type { ReplyDigest } from './notification-self-reply'
import type { RowCheck } from './notification-target'

export interface EvidenceGrant {
  expires: number
  challenge: string
  ticket: string
}
const unavailable = '未能在原评论下核实唯一的本人回复。请核对署名、发布时间和页面遮挡，勿重复发送。'

function checked(evidence?: ReplyDigest) {
  if (!evidence) {
    throw Error(unavailable)
  }

  const { identity, words, author, posted } = evidence

  if (
    ![identity, words, author].every(value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value)) ||
    typeof posted !== 'string' ||
    !/^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)$/.test(posted)
  ) {
    throw Error(unavailable)
  }

  return { identity, words, author, posted }
}

export async function verifyResponse(
  session: LibrarySession & { refreshInbox?: () => void },
  list: ListSample,
  request: Record<string, unknown>,
  original: RowCheck,
  proof: string,
  grant: Partial<EvidenceGrant>,
  remaining: () => number
) {
  const { expires, challenge, ticket } = grant

  if (
    !expires ||
    !Number.isFinite(expires) ||
    expires * 1000 > original.expires ||
    !challenge ||
    !/^[a-f0-9]{64}$/.test(challenge) ||
    !ticket ||
    !/^[a-f0-9]{32}$/.test(ticket)
  ) {
    throw Error(stale)
  }

  const left = () => Math.min(remaining(), expires * 1000 - Date.now())
  const scope = { ...original, proof, replyChallenge: challenge, expires: expires * 1000 }

  const result = await boundedRead(
    () => checkRow(session.guest, session.origin, session.binding.site, list, scope),
    left(),
    () => Error(stale)
  ).catch(() => {
    throw Error(unavailable)
  })

  const evidence = checked(result.evidence)

  const saved = await boundedRead(
    () => session.api<SiteObservation>(path, { ...request, action: 'reply_finish', ticket, proof, evidence }),
    left(),
    () => Error(stale)
  )
    .catch(() => {
      throw Error('核对记录未确认，请返回原消息查看，勿重复发送。')
    })
    .finally(session.refreshInbox)

  session.check()

  if (!saved?.at) {
    throw Error(unavailable)
  }

  return observationText(saved) + '仅为网页观察，未自动办结。请结束接管并返回原评论。'
}
