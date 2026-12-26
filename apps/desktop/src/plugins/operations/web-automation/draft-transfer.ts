import { sensitiveLessonText } from '../lesson-privacy'
import { inspectSiteLogin } from '../site-login'
import type { Api, Guest } from '../types'

import { type DraftSample, fields, inspectDraft } from './draft-fields'
import { type PurposeCheck, purposeSource } from './draft-route'
import { current, digest } from './surface'

export interface Preview {
  training_version?: number
  option: string
  ticket: string
  account: string
  origin: string
  title: string
  body: string
}

export interface TransferContext {
  api: Api
  guest: Guest
  check: () => void
  origin: string
  site: string
  sample: DraftSample
  payload: Record<string, unknown>
}

interface TextInput {
  url: string
  account: string
  title: string
  body: string
  expires: number
  shape: DraftSample
}

const path = '/worker/draft-lesson'
export const uncertain = '填写结果未确认，网站可能已自动保存。请手动核对，不要重复填写。'

export async function previewDraft({ api, origin, sample, payload, check }: TransferContext, option: string) {
  const preview = await api<Preview>(path, { ...payload, action: 'preview', limits: sample.limits, option })

  if (preview.origin !== origin || (await digest(preview.account)) !== sample.principal || !preview.ticket) {
    throw Error('网站或账号已改变，请重新检查登录')
  }

  check()

  return { ...preview, option }
}

// Serialized into the held guest. No button, submit, keyboard, change or input events.
// Only the two approved text fields are touched, in the same turn as the final scan.
async function place(
  input: TextInput,
  scan: typeof fields,
  login: typeof inspectSiteLogin,
  sensitive: typeof sensitiveLessonText,
  purpose: PurposeCheck
) {
  if (location.href !== input.url || document.hidden) {
    return false
  }

  const account = await login(location.origin, 'manual-draft')

  if (account.state !== 'logged_in' || account.account_id !== input.account) {
    return false
  }

  const { rule, limits, documentTime } = input.shape
  const live = scan(input.url, sensitive, purpose, rule.path === 'learned')

  if (
    !live ||
    live.intent !== rule.intent ||
    live.documentTime !== documentTime ||
    live.title !== rule.title ||
    live.body !== rule.body ||
    live.order !== rule.order ||
    live.titleLimit !== limits.title ||
    live.bodyLimit !== limits.body
  ) {
    return false
  }

  const title = document.querySelector<HTMLInputElement>('form input')
  const plain = rule.body === 'plaintext'
  const body = document.querySelector(plain ? 'form div[contenteditable]' : 'form textarea')

  if (!title || !body || Date.now() >= input.expires || document.hidden) {
    return false
  }

  const heading = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!

  const text = plain
    ? Object.getOwnPropertyDescriptor(Node.prototype, 'textContent')!
    : Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!

  heading.set!.call(title, input.title)
  text.set!.call(body, input.body)

  return heading.get!.call(title) === input.title && text.get!.call(body) === input.body
}

async function deliver(context: TransferContext, preview: Preview, expires: number, started: number) {
  const { origin, guest, site, sample, check } = context
  const live = await inspectDraft(guest, origin, site)
  check()
  const url = origin + sample.pathname
  current(guest, url)

  if (
    JSON.stringify(live) !== JSON.stringify(sample) ||
    performance.now() - started >= 5000 ||
    !Number.isFinite(expires) ||
    Date.now() >= expires ||
    !window.document.hasFocus()
  ) {
    throw Error(uncertain)
  }

  const input: TextInput = {
    url,
    shape: sample,
    account: preview.account,
    title: preview.title,
    body: preview.body,
    expires
  }

  const args = [JSON.stringify(input), fields.toString(), inspectSiteLogin.toString(), sensitiveLessonText.toString(),
    purposeSource()]

  const success = await guest.executeJavaScript('(' + place.toString() + ')(' + args.join(',') + ')')
  check()

  if (success !== true) {
    throw Error(uncertain)
  }
}

export async function fillDraft(context: TransferContext, preview: Preview) {
  const { api, sample, payload, check } = context

  if (!window.document.hasFocus()) {
    throw Error('请回到当前窗口重新识别')
  }

  const started = performance.now()

  try {
    const grant = await api<{ attempt: string; expires: number }>(path, {
      ...payload,
      action: 'fill',
      option: preview.option,
      ticket: preview.ticket,
      accept_autosave: true,
      limits: sample.limits
    })

    check()

    if (!/^[0-9a-f]{32}$/.test(grant.attempt)) {
      throw Error(uncertain)
    }

    await deliver(context, preview, grant.expires * 1000, started)
    const receipt = await api<{ transfer: string }>(path, { ...payload, action: 'record', attempt: grant.attempt })

    if (receipt.transfer !== 'filled') {
      throw Error(uncertain)
    }
  } catch {
    // A network or guest error may include a serialized script. Never surface draft text in diagnostics.
    throw Error(uncertain)
  }
}
