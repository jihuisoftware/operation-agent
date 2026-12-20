import { sensitiveLessonText } from './lesson-privacy'
import type { ManualPlatform } from './workspace-state'

const credential = /(?:^|[?&#;/\s])(?:code|auth|authorization|ticket|key|jwt|password|passwd|pwd|otp|pin|passcode|secret|(?:access|id|refresh|xsec|auth|session|oauth|csrf)?[-_.]?token|(?:api|access)[-_.]?key|client[-_.]?secret|(?:auth|authorization|verification|one[-_.]?time)[-_.]?code|oauth[-_.]?verifier|session(?:[-_.]?id)?|(?:x-amz-)?signature|sig|验证码|驗證碼|密码|密碼)\s*[:=]/u
const privatePath = /\/(?:reset[-_]?password|password[-_]?reset|magic[-_]?link|verify[-_]?email|token)\/[^/?#]+|:\/\/[^/?#&]*@/u

export function temporaryLink(input: string) {
  let value = input

  for (let depth = 0; depth < 3; depth++) {
    const text = value.normalize('NFKC').toLowerCase()

    if (credential.test(text) || privatePath.test(text)) { return true }

    for (const [, word] of text.matchAll(/[?&#;](?:q|query|keyword|search|kw|s)=([^&#;]+)/gu)) {
      if (sensitiveLessonText(word.replaceAll('+', ' '), 'keyword')) { return true }
    }

    if (!/%[0-9a-f]{2}/iu.test(value)) { return false }

    let decoded: string

    try {
      decoded = decodeURIComponent(value)
    } catch {
      return true
    }

    if (decoded === value) { return false }

    value = decoded
  }

  return true
}

// An older backend can still return a raw address. Mask it before publishing
// the catalog so neither a tab nor a topic picker can navigate to that link.
export function displayShortcut(page: ManualPlatform): ManualPlatform {
  const hideName = temporaryLink(page.name)

  if (!page.needs_home_confirmation && !hideName && !temporaryLink(page.url)) { return page }

  const target = URL.parse(page.url)
  const home = target && ['http:', 'https:'].includes(target.protocol) ? target.origin + '/' : ''

  return { id: page.id, name: hideName ? target?.hostname || '手动平台' : page.name,
    url: home, needs_home_confirmation: true }
}
