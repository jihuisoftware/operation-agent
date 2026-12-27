import { sensitiveLessonText } from '../lesson-privacy'
import { inspectSiteLogin } from '../site-login'
import type { Api, Guest } from '../types'

import { type DraftSample, fields, inspectDraft, type WrittenFields } from './draft-fields'
import { type PurposeCheck, purposeSource } from './draft-route'
import { outlineRegion } from './field-outline'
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

interface EditorInput {
  url: string
  expires: number
  shape: DraftSample
}

interface TextInput extends EditorInput {
  account: string
  title: string
  body: string
}

export type DraftField = 'title' | 'body'

interface MarkInput extends EditorInput {
  field: DraftField
  marker: string
}

interface Editor extends Omit<WrittenFields, 'literal'> {
  unchanged: (written: WrittenFields, identical: () => boolean) => Promise<boolean>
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

// Serialized with just one operation. Marking never sends the text setter,
// the manuscript, or any review or transfer credentials to the guest.
async function inEditor<T extends TextInput | MarkInput>(
  input: T,
  apply: (input: T, editor: Editor) => boolean | Promise<boolean>,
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

    return account.state === 'logged_in' && account.account_id === expected
  }

  if (!active()) {return false}

  const expected = 'account' in input ? input.account : (await login(location.origin, 'manual-draft')).account_id

  if (!expected || await hash(expected) !== input.shape.principal) {return false}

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

  // No async gap between this scan and the selected local action.
  return apply(input, {
    form: title.form, title, body,
    unchanged: async (written, identical) => active() && await signedIn() && Boolean(matches(written)) && identical()
  })
}

function mark(outline: typeof outlineRegion, input: MarkInput, editor: Editor) {
  return outline(null, [editor[input.field]], input.marker)
}

async function place(input: TextInput, {title, body, form, unchanged}: Editor) {
  const plain = input.shape.rule.body === 'plaintext'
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

    if (!(await unchanged(written, identical))) {
      return false
    }
  }

  return true
}

type Operation = Pick<TextInput, 'account' | 'title' | 'body'> | Pick<MarkInput, 'field' | 'marker'>

function script(input: TextInput | MarkInput) {
  const action = 'field' in input
    ? '(' + mark.toString() + ').bind(null,' + outlineRegion.toString() + ')'
    : place.toString()

  const args = [JSON.stringify(input), action, fields.toString(), inspectSiteLogin.toString(), sensitiveLessonText.toString(),
    purposeSource(), digest.toString()]

  return '(' + inEditor.toString() + ')(' + args.join(',') + ')'
}

async function perform(context: TransferContext, operation: Operation, deadline: number, started: number) {
  const { origin, guest, site, sample, check } = context
  const url = origin + sample.pathname
  const expires = Math.min(deadline, Date.now() + 5000 - (performance.now() - started))
  let closed = false

  function active() {
    check()
    current(guest, url)

    return !closed && Number.isFinite(expires) && Date.now() < expires &&
      performance.now() - started < 5000 && window.document.hasFocus()
  }

  async function invoke() {
    const live = await inspectDraft(guest, origin, site)

    // A late response to the empty-page inspection must never start a write.
    if (!active() || JSON.stringify(live) !== JSON.stringify(sample)) {return false}

    return guest.executeJavaScript(script({ ...operation, url, shape: sample, expires }))
  }

  if (!active()) {throw Error(uncertain)}

  // The guest may suspend either an inspection or an animation frame.
  let timer: number | undefined

  try {
    const expired = new Promise<false>(resolve => {
      timer = window.setTimeout(() => resolve(false), expires - Date.now())
    })

    const success = await Promise.race([invoke(), expired])

    if (success !== true || !active()) {throw Error(uncertain)}
  } finally {
    closed = true
    window.clearTimeout(timer)
  }
}

export async function locateDraftField(context: TransferContext, field: DraftField, marker: string) {
  const started = performance.now()
  const result = await context.api<{ expires: number }>(path, { ...context.payload, action: 'locate' })
  context.check()

  try {
    await perform(context, { field, marker }, result.expires * 1000, started)
  } catch {
    throw Error('无法标出字段。请确认页面和账号未变，将输入框移到可见位置后重新识别。')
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

    const { account, title, body } = preview
    await perform(context, { account, title, body }, grant.expires * 1000, started)
    const receipt = await api<{ transfer: string }>(path, { ...payload, action: 'record', attempt: grant.attempt })

    if (receipt.transfer !== 'filled') {
      throw Error(uncertain)
    }
  } catch {
    // A network or guest error may include a serialized script. Never surface draft text in diagnostics.
    throw Error(uncertain)
  }
}
