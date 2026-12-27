import { sensitiveLessonText } from '../lesson-privacy'
import { inspectSiteLogin } from '../site-login'
import type { Api, Guest } from '../types'

import { type DraftSample, fields, inspectDraft, type WrittenFields } from './draft-fields'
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
  purpose: PurposeCheck,
  hash: typeof digest
) {
  function active() {
    return location.href === input.url && !document.hidden && Date.now() < input.expires
  }

  async function signedIn() {
    const account = await login(location.origin, 'manual-draft')

    return account.state === 'logged_in' && account.account_id === input.account
  }

  if (!active()) {return false}

  const { rule, limits, documentTime } = input.shape
  const binding = scan(input.url, sensitive, purpose, rule.path === 'learned')?.binding

  if (binding === undefined || (binding ? await hash(binding) : undefined) !== rule.field_digest) {
    return false
  }

  function matches(written?: WrittenFields) {
    const live = scan(input.url, sensitive, purpose, rule.path === 'learned', written)

    return live && live.binding === binding && live.intent === rule.intent && live.documentTime === documentTime &&
      live.title === rule.title && live.body === rule.body && live.order === rule.order &&
      live.titleLimit === limits.title && live.bodyLimit === limits.body && active()
  }

  if (!(await signedIn()) || !matches()) {return false}

  const title = document.querySelector<HTMLInputElement>('form input')
  const plain = rule.body === 'plaintext'

  const body = document.querySelector<HTMLDivElement | HTMLTextAreaElement>(
    plain ? 'form div[contenteditable]' : 'form textarea'
  )

  if (!title?.form || !body) {
    return false
  }

  const form = title.form
  const heading = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!

  const text = plain
    ? Object.getOwnPropertyDescriptor(Node.prototype, 'textContent')!
    : Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!

  heading.set!.call(title, input.title)
  text.set!.call(body, input.body)

  const written = { title, body, form, literal: plain ? body.firstChild : null }
  const identical = () => heading.get!.call(title) === input.title && text.get!.call(body) === input.body

  if (!identical()) {return false}

  // A controlled editor can restore its old state on the next render or
  // shortly afterwards. The remaining checks are read-only and return a boolean.
  for (const delay of [0, 300]) {
    await new Promise<void>(resolve => requestAnimationFrame(() => setTimeout(resolve, delay)))

    if (!active() || !(await signedIn()) || !matches(written) || !identical()) {
      return false
    }
  }

  return true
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
    expires: Math.min(expires, Date.now() + 5000 - (performance.now() - started))
  }

  const args = [JSON.stringify(input), fields.toString(), inspectSiteLogin.toString(), sensitiveLessonText.toString(),
    purposeSource(), digest.toString()]

  // Backgrounded guests may suspend animation frames. Do not hold the panel
  // open past the grant or promote a late answer to a confirmed transfer.
  let timer: number | undefined

  try {
    const success = await Promise.race([
      guest.executeJavaScript('(' + place.toString() + ')(' + args.join(',') + ')'),
      new Promise<false>(resolve => {
        timer = window.setTimeout(() => resolve(false), input.expires - Date.now())
      })
    ])

    check()
    current(guest, url)

    if (success !== true || !window.document.hasFocus() || Date.now() >= input.expires ||
        performance.now() - started >= 5000) {
      throw Error(uncertain)
    }
  } finally {
    window.clearTimeout(timer)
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
