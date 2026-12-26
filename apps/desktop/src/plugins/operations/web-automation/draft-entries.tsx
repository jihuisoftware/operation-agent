import { Button } from '@hermes/plugin-sdk'

import { type PublicContext, publicContextSource, sensitiveLessonText } from '../lesson-privacy'
import { inspectSiteLogin } from '../site-login'
import type { Api, Guest } from '../types'

import { classifyEntry, type DraftPurpose, type DraftRoute, purposes, safeDraftPath } from './draft-route'
import { current, digest } from './surface'

interface Entry {
  intent: DraftPurpose
  path: string
}

interface Findings {
  entries: Entry[]
  documentTime: number
  account: string
}

interface Marker {
  result: Findings
  index: number
}

interface Progress {
  route: DraftRoute
  version: number
  blocked: boolean
  passes: number
}

interface Pick {
  entry: Entry
  progress?: Progress
}

export interface Discovery {
  fingerprint: string
  expires: number
  picks: Pick[]
  marked?: number
}

export interface EntryRequest {
  discover: true
  mark?: { discovery: Discovery; index: number }
}

interface Context {
  guest: Guest
  api: Api
  check: () => void
  home: string
  binding: { site: string; worker: string; local: boolean; version: number }
  generation: number
}

// Serialize the reader together with the same path and purpose checks as the
// editor. The only optional interaction is a temporary outline, never a click.
async function scan(
  home: string, site: string, mark: Marker | null,
  allowed: PublicContext, sensitive: typeof sensitiveLessonText, login: typeof inspectSiteLogin,
  classify: typeof classifyEntry, safe: typeof safeDraftPath
) {
  function valid() {
    return location.href === home && !document.hidden && allowed(location.origin, location.pathname) &&
      !sensitive(document.title, 'field') &&
      !document.querySelector('dialog,[aria-busy="true"],[class*=captcha i],[class*=verify-box i]')
  }

  function entry(node: HTMLAnchorElement) {
    if (node.origin !== location.origin || node.href !== node.origin + node.pathname ||
      node.href === home || !safe(node.pathname, sensitive) || !node.getClientRects().length ||
      node.checkVisibility?.({checkOpacity: true, checkVisibilityCSS: true}) === false ||
      node.closest('form,article,[role=feed],[hidden],[inert],[aria-hidden=true],[aria-disabled=true],[onclick],[download],[target],[ping]') ||
      node.querySelector('input,button,img,svg,textarea')) {return null}

    const intent = classify((node.innerText || node.textContent || '').trim())

    if (!intent) {return null}

    for (const name of ['title', 'aria-label']) {
      const label = node.getAttribute(name)

      if (label && classify(label.trim()) !== intent) {return null}
    }

    return { path: node.pathname, intent }
  }

  if (!valid()) {return null}
  const account = await login(location.origin, site)

  if (!valid() || account.state !== 'logged_in' || !/^[\w.-]{1,100}$/.test(account.account_id) ||
      account.account_id.startsWith('web-')) {return null}

  const links = document.querySelectorAll<HTMLAnchorElement>('header a[href],nav a[href],[role=navigation] a[href],main a[href]')

  if (links.length > 100) {return null}

  const entries: Entry[] = []
  const nodes: HTMLAnchorElement[] = []

  for (const node of links) {
    const item = entry(node)

    if (!item) {continue}

    if (entries.length === 3 || entries.some(old => old.path === item.path)) {return null}
    entries.push(item)
    nodes.push(node)
  }

  const result = {entries, account:account.account_id, documentTime:performance.timeOrigin}

  if (!mark) {return result}

  if (JSON.stringify(mark.result) !== JSON.stringify(result)) {return null}
  const node = nodes[mark.index]

  if (!node) {return null}
  const box = node.getBoundingClientRect()
  const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2)

  if (!hit || !node.contains(hit)) {return null}
  node.animate([{outline:'3px solid #008576'}, {outline:'3px solid transparent'}], {duration:3500})

  return true
}

const stale = '页面、账号或入口已变化，或入口不在当前视野中。请重新查找。'

function validFindings(value: Findings | null): value is Findings {
  if (!value || typeof value.account !== 'string' || !/^[\w.-]{1,100}$/.test(value.account) ||
    value.account.startsWith('web-') || !Number.isFinite(value.documentTime) ||
    !Array.isArray(value.entries) || !value.entries.length || value.entries.length > 3) {
    return false
  }

  const seen = new Set<string>()

  for (const row of value.entries) {
    if (!row || Object.keys(row).length !== 2 || typeof row.intent !== 'string' || !Object.hasOwn(purposes, row.intent) ||
        typeof row.path !== 'string' || !safeDraftPath(row.path, sensitiveLessonText) || seen.has(row.path)) {
      return false
    }

    seen.add(row.path)
  }

  return true
}

async function probe(ctx: Context, home: string, marker: Marker | null) {
  const args = [JSON.stringify(home), JSON.stringify(ctx.binding.site), JSON.stringify(marker),
    publicContextSource(), sensitiveLessonText.toString(), inspectSiteLogin.toString(),
    classifyEntry.toString(), safeDraftPath.toString()]

  ctx.check()
  current(ctx.guest, home)

  const result = await ctx.guest.executeJavaScript('(' + scan.toString() + ')(' + args.join(',') + ')').catch(() => {
    // A guest exception may contain its own script, account or page text.
    throw Error(stale)
  })

  ctx.check()
  current(ctx.guest, home)

  return result
}

async function matches(site: string, entry: Entry, state: Progress | null) {
  if (!state) {return undefined}
  const route = state.route

  if (route.path === entry.path || (route.intent === entry.intent && route.path_digest === await digest([site, entry.path]))) {
    return state
  }

  return undefined
}

export async function discoverEntries(ctx: Context, request: EntryRequest): Promise<Discovery> {
  const url = new URL(ctx.home)

  if (url.protocol !== 'https:' || url.href !== url.origin + url.pathname ||
      (url.pathname !== '/' && !safeDraftPath(url.pathname, sensitiveLessonText))) {
    throw Error('请先确认网站首页为不带参数的公开 HTTPS 地址。')
  }

  if (ctx.guest.getURL() !== url.href) {
    throw Error('请先手动打开已添加的网站首页，核对账号后再查找。')
  }

  const result: Findings | null = await probe(ctx, url.href, null)

  if (!validFindings(result)) {
    throw Error('未找到可明确核对的新建入口。请检查登录和页面状态，或手动打开空白编辑页。')
  }

  const { binding, generation } = ctx
  const { mark } = request
  const principal = await digest(result.account)
  const sample = await digest([binding.site, principal, result.documentTime])
  const fingerprint = await digest([sample, binding, generation, result.entries])
  const expires = mark ? mark.discovery.expires : performance.now() + 90000

  if (mark && (mark.discovery.fingerprint !== fingerprint || performance.now() >= expires)) {
    throw Error(stale)
  }

  ctx.check()

  const {state} = await ctx.api<{state: Progress | null}>('/worker/draft-lesson', {
    ...binding, generation, principal, sample, action:'entries'
  })

  const picks = await Promise.all(result.entries.map(async entry => ({
    entry, progress: await matches(binding.site, entry, state)
  })))

  ctx.check()

  if (mark) {
    if (performance.now() >= expires || JSON.stringify(picks) !== JSON.stringify(mark.discovery.picks) ||
        await probe(ctx, url.href, {result, index:mark.index}) !== true) {
      throw Error(stale)
    }
  }

  return {fingerprint, expires, picks, marked:mark?.index}
}

function progressLabel(progress?: Progress) {
  if (!progress) {return '待示范'}

  if (progress.blocked) {return '原规则已冻结'}

  return progress.passes === 2 ? '路径已验证' : '已验证 ' + progress.passes + '/2 次'
}

interface ListProps {
  discovery: Discovery
  run: (request: EntryRequest) => Promise<void>
}

export function DraftEntries({ discovery, run }: ListProps) {
  return <section aria-label="候选新建入口" className="space-y-2">
    <p>请在 90 秒内点「标出入口」，自行打开链接，再识别空白草稿页。进入后仍需核对账号和编辑区。</p>
    {discovery.picks.map(({entry, progress}, index) => (
      <div className="flex flex-wrap items-center gap-2 rounded border p-2" key={entry.path}>
        <span>{purposes[entry.intent]} · {progressLabel(progress)}</span>
        <span className="min-w-0 flex-1 break-all font-mono text-xs">{entry.path}</span>
        <Button aria-label={'标出入口 ' + entry.path} onClick={() => void run({discover:true, mark:{discovery,index}})}
          size="sm" variant="outline">标出入口</Button>
        {discovery.marked === index && <p className="w-full" role="status">已在网页中标出，请自行打开。</p>}
      </div>
    ))}
  </section>
}
