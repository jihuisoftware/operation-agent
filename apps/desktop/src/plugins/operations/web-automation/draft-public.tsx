import { Button } from '@hermes/plugin-sdk'

import { articleLayout, comparisonSource, type Layout } from '../article-reader'
import { articleKey, articleRoutes } from '../article-route'
import { boundedRead } from '../browser-timeouts'
import { type DraftObservation, observationText } from '../draft-observation'
import { sensitiveLessonText } from '../lesson-privacy'

import { pageSource } from './lesson-account'
import type { LibrarySession } from './lesson-library'
import { current, digest } from './surface'

const path = '/worker/draft-lesson'
const stale = '作品页、账号或许可已变化，请重新识别。'
const unavailable = '请打开本人在本站的公开作品。需能核对正文版式、作者链接和发布时间，页面不能含敏感内容。'
const token = /^[a-f0-9]{32}$/
const hash = /^[a-f0-9]{64}$/

interface Session extends Pick<LibrarySession, 'api' | 'guest' | 'origin' | 'binding' | 'check'> {
  supported: boolean
}

interface Page {
  url: URL
  actor: string
  documentTime: number
  layout: Layout
  principal: string
  sample: string
}

interface Decision {
  review: string
  expires: number
}

export interface PublicChoice extends Page, Decision {
  generation: number
  version: number
}

interface Permit {
  ticket: string
  challenge: string
  expires: number
}

interface Evidence {
  layout: Layout
  digest: string
  author: string
  published: string
}

export interface PublicAction {
  publicPage: true | PublicChoice
}

function address({ guest, origin, supported, binding }: Session) {
  if (!supported) {
    throw Error('当前后台不支持直接核对公开作品，请更新后再试。')
  }

  const url = new URL(guest.getURL())
  const item = url.pathname.split('/').filter(Boolean).at(-1) ?? ''

  const unsafe =
    /auth|captcha|cookie|inbox|login|message|password|private|profile|secret|session|token|verify|wallet|otp/i

  if (
    !/^manual-[a-f0-9]{32}$/.test(binding.site) ||
    url.protocol !== 'https:' ||
    url.href !== origin + url.pathname ||
    !articleKey(articleRoutes, url.pathname) ||
    unsafe.test(item) ||
    sensitiveLessonText(item, 'keyword')
  ) {
    throw Error('请手动打开本站的公开作品页，网址不能包含参数、锚点或敏感信息。')
  }

  current(guest, url.href)

  return url
}

interface Identity {
  actor: string
  documentTime: number
}

// Serialized into the held guest. Never embed a manuscript, its expected
// digest, the review token or the single-use ticket.
async function samplePage(
  account: () => Promise<Identity | null>,
  sample: () => { layout: string } | null | Promise<Evidence | null>,
  expected?: Identity & { until: number }
) {
  const valid = (login: Identity | null) =>
    !!login &&
    !!expected &&
    login.actor === expected.actor &&
    login.documentTime === expected.documentTime &&
    Date.now() < expected.until

  const before = await account()

  if (!expected) {
    return before ? { ...before, layout: (await sample())?.layout } : null
  }

  if (!valid(before)) {
    return null
  }

  const result = await sample()

  return valid(await account()) ? result : null
}

function source(url: URL, site: string, proof?: { page: Page; permit: Permit }) {
  const inspect = comparisonSource(
    url,
    proof && {
      actor: proof.page.actor,
      layout: proof.page.layout,
      challenge: proof.permit.challenge
    }
  )

  const args = ['()=>' + pageSource(url, site), '()=>' + inspect]

  if (proof) {
    const { actor, documentTime } = proof.page
    args.push(JSON.stringify({ actor, documentTime, until: proof.permit.expires * 1000 }))
  }

  return '(' + samplePage.toString() + ')(' + args.join(',') + ')'
}

async function identify(session: Session) {
  const { guest, binding, check } = session
  const url = address(session)

  const result = await boundedRead(
    () => guest.executeJavaScript(source(url, binding.site)),
    5000,
    () => Error(stale)
  )

  check()

  if (
    !result ||
    !Number.isFinite(result.documentTime) ||
    typeof result.actor !== 'string' ||
    !/^[\w.-]{1,100}$/.test(result.actor) ||
    result.actor.startsWith('web-') ||
    !articleLayout(result.layout)
  ) {
    throw Error(unavailable)
  }

  const { actor, documentTime, layout } = result
  const principal = await digest(actor)
  const sample = await digest([binding.site, principal, documentTime, url.pathname, layout])
  check()

  return { url, actor, documentTime, layout, principal, sample }
}

function payload({ binding }: Session, page: Page) {
  return { ...binding, path: page.url.pathname, layout: page.layout, sample: page.sample, principal: page.principal }
}

function fresh(end: number) {
  if (!Number.isFinite(end) || end * 1000 <= Date.now()) {
    throw Error(stale)
  }
}

export async function inspectPublicPage(session: Session): Promise<PublicChoice> {
  const page = await identify(session)
  const { api, binding, check } = session
  const review = await api<Decision>(path, { ...payload(session, page), action: 'public_inspect' })
  check()

  if (!token.test(review.review)) {
    throw Error(stale)
  }

  fresh(review.expires)

  return {
    ...page,
    review: review.review,
    expires: review.expires,
    generation: binding.generation,
    version: binding.version
  }
}

export async function comparePublicPage(session: Session, choice: PublicChoice) {
  const { api, binding, check, guest } = session
  fresh(choice.expires)

  if (binding.generation !== choice.generation || binding.version !== choice.version) {
    throw Error(stale)
  }

  const page = await identify(session)

  if (page.sample !== choice.sample) {
    throw Error(stale)
  }

  const body = payload(session, page)
  const started = performance.now()
  const permit = await api<Permit>(path, { ...body, action: 'public_read', review: choice.review })
  check()
  fresh(permit.expires)

  if (!token.test(permit.ticket) || !token.test(permit.challenge) || permit.expires > choice.expires) {
    throw Error(stale)
  }

  const script = source(page.url, binding.site, { page, permit })
  const timeout = Math.min(permit.expires * 1000 - Date.now(), 5000 - (performance.now() - started))

  const evidence: Evidence | null = await boundedRead(
    () => guest.executeJavaScript(script),
    timeout,
    () => Error(stale)
  )

  check()
  fresh(permit.expires)

  if (
    performance.now() - started >= 5000 ||
    !evidence ||
    evidence.layout !== page.layout ||
    typeof evidence.digest !== 'string' ||
    !hash.test(evidence.digest) ||
    typeof evidence.author !== 'string' ||
    !hash.test(evidence.author) ||
    typeof evidence.published !== 'string' ||
    !/^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)$/.test(evidence.published)
  ) {
    throw Error(unavailable)
  }

  const receipt = await api<DraftObservation>(path, {
    ...body,
    action: 'public_finish',
    ticket: permit.ticket,
    words: evidence.digest,
    author: evidence.author,
    published: evidence.published
  }).catch(() => {
    throw Error('未能确认比对结果。请到本站首页查看填写记录，并检查作品内容是否与原稿一致。请勿重复提交。')
  })

  check()

  return observationText(receipt)
}

interface Props {
  choice: PublicChoice
  confirm: () => void
  cancel: () => void
}

export function PublicDecision({ choice, confirm, cancel }: Props) {
  return (
    <section aria-label="核对公开作品" className="space-y-2">
      <strong>只读核对 · 当前账号 {choice.actor}</strong>
      <p className="break-all">{choice.url.href}</p>
      <p>
        确认后，助手会在当前网页核对署名和时间，用标题和正文的摘要比对本主题的填写记录。不会采集原文、登记发布或重复提交。
      </p>
      <div className="flex flex-wrap gap-2">
        <Button onClick={confirm} size="sm">
          只核对这篇作品
        </Button>
        <Button onClick={cancel} size="sm" variant="outline">
          取消核对
        </Button>
      </div>
    </section>
  )
}
