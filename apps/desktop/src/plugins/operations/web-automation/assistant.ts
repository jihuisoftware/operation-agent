import { sensitiveLessonText } from '../lesson-privacy'
import { inspectLoginPage } from '../login-page'
import { discoverEntries, sameEntry } from '../search-discovery'
import type { Api, Guest } from '../types'

import type { Candidate, Surface } from './controls'
import {
  analyzePage,
  type Binding,
  labels,
  matchIndex,
  mouse,
  type Pick,
  selectControl
} from './engine'
import { applyHint } from './recovery'
import { current, inspect } from './surface'

export class UnresolvedStep extends Error {}

export interface Goal {
  kind: 'account' | 'discover' | 'list' | 'fields' | 'login' | 'open' | 'locate' | 'post' | 'comment' | 'search'
  name: string
}

const commands: Record<string, Goal['kind']> = {
  检查登录: 'account',
  检查登录状态: 'account',
  发现入口: 'discover',
  探索平台: 'discover',
  读取列表: 'list',
  查看表单: 'fields',
  查看表单字段: 'fields',
  打开登录页面: 'login',
  进入登录页: 'login',
  去登录: 'login',
  前往登录页面: 'login',
  打开登录页: 'login',
  进入登录页面: 'login',
  登录: 'login'
}

const forbidden =
  /提交|购买|授权|支付|转账|退出|注销|删除|绑定|发送|发帖|报名|投稿|点赞|关注|收藏|回复|验证码|密码|脚本|上传|填入|发布(?!页面)|私信|修改|注册|https?:|javascript:|cookie|bearer|token|[\d]{7,}/i

const normalize = (s: string) => s.replace(/^(?:麻烦|请|帮我|给我|先|再|并且)+/, '').trim()

function checkPrevious(previous?: Goal) {
  if (previous?.kind === 'comment') {
    throw Error('打开空评论框后必须结束')
  }

  if (previous?.kind === 'login') {
    throw Error('打开登录页后请先手动完成登录，再执行其他步骤')
  }
}

export function parse(text: string, site: string) {
  if (!text.trim() || text.length > 300) {
    throw Error('请输入 1 到 300 字的网页目标')
  }

  const parts = text
    .replace(/(?:但|且)?(?:不发(?:送|表|布)?评论|不要发送|不发送|不输入|不要评论)[。！]?$/, '')
    .split(/[，,。；;→\n]+|然后|接着/)
    .map(normalize)
    .filter(Boolean)

  if (!parts.length || parts.length > 20) {
    throw Error('一次请输入 1 到 20 个步骤')
  }

  const steps: Goal[] = []

  for (const part of parts) {
    if (forbidden.test(part)) {
      throw Error('网页助手只处理浏览、定位和空评论框。真实发布与互动请使用运营审批流程。')
    }

    checkPrevious(steps.at(-1))

    const search = part.match(/^(?:搜索|搜一下|查找关键词)[：: ]?(.{1,100})$/)

    if (search && search[1].trim() && !sensitiveLessonText(search[1], 'keyword')) {
      steps.push({ kind: 'search', name: search[1].trim() })

      continue
    }

    const kind = Object.hasOwn(commands, part) ? commands[part] : undefined

    if (kind) {
      steps.push({ kind, name: part })

      continue
    }

    const note = noteAction(part, site, steps)

    if (note) {
      steps.push(note)

      continue
    }

    const match = part.match(/^(找到|查找|定位|只定位|进入|打开|访问|前往|点击)([\p{L}· _-]{1,32})$/u)

    if (!match) {
      return null
    }

    const name = match[2].replace(/(?:页面|按钮|入口|页签)$/, '').trim()

    if (!name || /并|然后|且|接着/.test(name)) {
      return null
    }

    const locate = /找|定位/.test(match[1])

    if (!locate && /通知|消息|评论|登录|发布/.test(name)) {
      throw Error('请使用相应的登录、收件或发稿入口')
    }

    steps.push({ kind: locate ? 'locate' : 'open', name })
  }

  return steps
}

const methods: Record<string, string> = {
  memory: '复用经验',
  model: '结构模型',
  dom: 'DOM',
  ax: '无障碍树',
  manual: '人工示范',
  mouse: '浏览器鼠标',
  vision: '视觉模型'
}

const states = { logged_in: '已登录', logged_out: '未登录', verification: '需要验证', unknown: '无法确认' }
interface Context {
  api: Api
  guest: Guest
  binding: Binding
  check: () => Promise<void>
  origin: string
  guard: () => void
  progress?: (message: string) => void
  requireEvidence?: boolean
  visual?: boolean
}
const delay = (ms: number) => new Promise(resolve => setTimeout(resolve, ms))

function safeOrigin(guest: Guest, origin: string) {
  const url = new URL(guest.getURL())

  if (url.protocol !== 'https:' || url.origin !== origin || url.username || url.password) {
    throw Error('已离开目标站点，停止本次操作')
  }

  return url.href
}

export async function observe(ctx: Context) {
  ctx.guard()
  const url = safeOrigin(ctx.guest, ctx.origin)
  current(ctx.guest, url)
  const view = await inspect(ctx.guest, { kind: 'links', url })

  if (!ctx.binding.site.startsWith('manual-')) {
    const account = await ctx.guest.executeJavaScript(
      '(' + inspectLoginPage.toString() + ')(' + JSON.stringify(ctx.binding.site) + ')'
    )

    if (
      account?.state === 'verification' ||
      account?.state === 'logged_out' ||
      (account?.state === 'logged_in' && view.login !== 'logged_out')
    ) {
      view.login = account.state
      view.identity = account.account_id || ''
    }
  }

  current(ctx.guest, url)
  ctx.guard()

  return view
}

function describe(view: Surface, kind: Goal['kind']) {
  if (kind === 'account') {
    return states[view.login] + (view.identity ? ' · 已识别账号标识' : ' · 本次只检查登录迹象')
  }

  if (view.privatePage) {
    throw Error('敏感页面停止观察，请在网页内处理')
  }

  if (kind === 'fields') {
    return '可见表单控件 ' + view.counts.fields + ' 个，不读取填写内容'
  }

  if (kind === 'list') {
    return view.counts.lists ? '识别到 ' + view.counts.lists + ' 条可见列表项' : '未识别到明确列表，不能确认是否为空'
  }

  const found = Object.keys(labels).filter(k => matchIndex(view.controls, k, labels[k][0]) >= 0)

  return [
    '发现 ' + view.controls.length + ' 个站内导航',
    ...found.map(k => labels[k][0]),
    ...(view.counts.search ? ['搜索框'] : [])
  ].join(' · ')
}

async function waitUntil(ctx: Context, match: () => Promise<boolean>) {
  const deadline = Date.now() + 10000

  do {
    ctx.guard()
    safeOrigin(ctx.guest, ctx.origin)

    if (!ctx.guest.isLoadingMainFrame?.() && (await match())) {
      await delay(220)
      ctx.guard()
      safeOrigin(ctx.guest, ctx.origin)

      if (!ctx.guest.isLoadingMainFrame?.() && (await match())) {
        return true
      }
    }

    await delay(140)
  } while (Date.now() < deadline)

  return false
}

function inconclusive(view: Surface, kind: Goal['kind']) {
  if (kind === 'account') {
    return view.login === 'unknown'
  }

  if (kind === 'discover') {
    return !view.controls.length && !view.counts.search
  }

  if (kind === 'fields') {
    return !view.counts.fields
  }

  return !view.counts.lists
}

async function recoverRead(ctx: Context, kind: Goal['kind'], view: Surface, url: string, check: () => Promise<void>) {
  const failure = await analyzePage(
    ctx.guest,
    ctx.api,
    ctx.binding,
    check,
    url,
    kind,
    view.identity,
    !!ctx.visual,
    ctx.progress
  )

  await applyHint(ctx.guest, url, failure?.next, check)

  await check()

  return observe(ctx)
}

async function readOnly(ctx: Context, step: Goal, view: Surface, url: string, check: () => Promise<void>) {
  if (ctx.requireEvidence && ctx.binding.local && !view.privatePage && inconclusive(view, step.kind)) {
    throw new UnresolvedStep(describe(view, step.kind) + '。本步未核实，已暂停后续操作。')
  }

  if (!inconclusive(view, step.kind) || view.privatePage || ctx.binding.local) {
    return describe(view, step.kind)
  }

  const after = await recoverRead(ctx, step.kind, view, url, check)

  if (inconclusive(after, step.kind)) {
    throw new UnresolvedStep(describe(after, step.kind) + '。未能从当前网页核实，请手动查看。')
  }

  return describe(after, step.kind)
}

async function entryOpened(guest: Guest) {
  const url = guest.getURL()
  const view = await inspect(guest, { kind: 'login', url })

  return Boolean(view.loginPage || view.login === 'verification')
}

export async function perform(ctx: Context, step: Goal, view: Surface, demonstration?: Candidate) {
  const { guest, binding, api } = ctx
  const url = safeOrigin(guest, ctx.origin)

  const check = async () => {
    await ctx.check()
    current(guest, url)
    const now = await observe(ctx)

    if (now.privatePage) {
      throw Error('当前页面出现敏感输入，请手动核对')
    }

    if (view.login !== now.login || view.identity !== now.identity) {
      throw Error('账号状态改变，已停止操作')
    }
  }

  if (['account', 'discover', 'list', 'fields'].includes(step.kind)) {
    return readOnly(ctx, step, view, url, check)
  }

  if (step.kind === 'login' && view.login === 'logged_in') {
    return '已登录，保留当前会话'
  }

  if (step.kind === 'login' && view.loginPage) {
    return '登录页已打开，请在网页内手动登录'
  }

  if (view.privatePage || view.login === 'verification') {
    throw Error('请在当前页手动完成登录或验证，保留已有输入')
  }

  if (step.kind === 'search') {
    return searchSite(ctx, step.name, check, view, url)
  }

  if (step.kind === 'post') {
    return openNote(ctx, view, check)
  }

  const { comment, task, req } = controlGoal(step, view, url, binding.site)

  const skipped: Candidate[] = []

  const pick = () =>
    selectControl(
      guest,
      api,
      binding,
      check,
      req,
      task,
      step.name,
      view.identity,
      demonstration,
      skipped,
      ctx.visual,
      ctx.progress
    )

  let picked = await pick()

  if (!picked) {
    throw new UnresolvedStep(
      task === 'login'
        ? '未核实可打开的登录入口。请在网页内打开登录窗口，账号和验证码由你填写。'
        : '未核实可用的目标入口，请在网页内展开对应栏目再试。'
    )
  }

  if (step.kind === 'locate') {
    await check()
    await inspect(guest, { ...req, target: picked.target, action: 'mark' })

    return (methods[picked.method] || '本地') + ' · 已高亮 ' + picked.name + '，未点击'
  }

  if (comment) {
    await openComposer(ctx, view, url, picked, check)

    return '评论框为空且已聚焦，未发送'
  }

  while (picked) {
    const result = await navigateOnce(ctx, step, view, req, picked, check)

    if (result) {
      return result
    }

    if (demonstration || binding.local) {
      break
    }

    await check()
    skipped.push(picked.target)
    ctx.progress?.('未核实页面变化 · 排除已尝试的入口并重新定位')
    picked = await pick()
  }

  throw Error('未核实目标页，已停止，未重复点击相同控件')
}

async function navigateOnce(
  ctx: Context,
  step: Goal,
  view: Surface,
  req: Parameters<typeof selectControl>[4],
  picked: Pick,
  check: () => Promise<void>
) {
  const { guest } = ctx
  const url = req.url
  const { target, method, name } = picked
  const prefix = methods[method] || '本地'
  let ok = false

  async function navigate() {
    const login = step.kind === 'login'

    try {
      if (target.role === 'tab') {
        await mouse(guest, req, target, check)
      } else {
        await inspect(guest, { ...req, target, action: login ? 'login' : 'open' })
      }
    } catch (e) {
      if (guest.getURL() === url && !guest.isLoadingMainFrame?.()) {
        throw e
      }
    }

    ok = await waitUntil(ctx, async () => {
      const here = new URL(guest.getURL())

      if (login) {
        return entryOpened(guest)
      }

      if (target.role === 'tab') {
        const now = await observe(ctx)
        const matches = now.controls.filter(c => c.role === 'tab' && c.name === target.name)

        return (
          !now.privatePage &&
          view.login === now.login &&
          view.identity === now.identity &&
          matches.length === 1 &&
          matches[0].selected
        )
      }

      if (here.pathname !== target.path) {
        return false
      }

      const now = await observe(ctx)

      return (
        !now.privatePage &&
        (!view.identity || view.identity === now.identity) &&
        guest.executeJavaScript('Boolean(document.querySelector("main,h1,article,nav,[role=main]"))')
      )
    })

    if (!ok) {
      return null
    }

    return prefix + (login ? ' · 请在网页内手动登录' : ' · 已核验 ' + name)
  }

  try {
    await check()

    return await navigate()
  } finally {
    ctx.guard()
    await ctx.check()
    await picked.finish(ok)
  }
}

async function openComposer(ctx: Context, view: Surface, url: string, first: Pick, check: () => Promise<void>) {
  const { guest, api, binding } = ctx
  const req = { kind: 'comment', url } as const
  let candidate: Pick | null = first
  const tried: Candidate[] = []

  async function verify(focus = true) {
    await check()

    return Boolean(await guest.executeJavaScript('(' + emptyEditor.toString() + ')(' + focus + ')'))
  }

  while (candidate) {
    await check()
    ctx.guard()
    guest.focus()
    const { target, finish } = candidate
    let success = false

    try {
      if (!(await verify(false))) {
        await mouse(guest, req, target, check)
        const until = Date.now() + 2000

        while (Date.now() < until && !(await verify())) {
          await delay(180)
        }
      }

      await delay(220)
      success = await verify()

      if (success) {
        return
      }
    } finally {
      ctx.guard()
      await ctx.check()
      await finish(success)
    }

    tried.push(target)
    candidate = await selectControl(
      guest,
      api,
      binding,
      check,
      req,
      'comment',
      '打开空评论框',
      view.identity,
      undefined,
      tried,
      ctx.visual,
      ctx.progress
    )
  }

  throw Error('空评论框未获得焦点，未输入、未发送')
}

function emptyEditor(focus: boolean) {
  if (focus) {
    const editors = [
      ...document.querySelectorAll<HTMLElement>(
        '#noteContainer .interactions [contenteditable=true],.undertake-comment textarea.comment-input,.interactions #content-textarea,.note-detail .interaction-container .comment-input'
      )
    ].filter(
      node =>
        node.getClientRects().length &&
        !node.closest(
          '.comment-item,[data-comment-id],form,.reply,[aria-hidden=true],[hidden],[inert],[readonly],[disabled]'
        )
    )

    if (editors.length === 1) {
      const editor = editors[0]
      const rect = editor.getBoundingClientRect()

      if (
        !((editor as HTMLTextAreaElement).value || editor.textContent || '').trim() &&
        !/回复|发送/.test(editor.getAttribute('placeholder') || '') &&
        editor.contains(document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2))
      ) {
        editor.focus({ preventScroll: true })
      }
    }
  }

  const el = document.activeElement as HTMLElement | null

  return (
    !!el?.closest('#noteContainer,.note-detail,.note-container') &&
    !!el.closest('.interactions,.undertake-comment,.input-box') &&
    !el.closest('.comment-item,[data-comment-id],form,.reply') &&
    (el.isContentEditable || el.matches('textarea.comment-input')) &&
    !((el as HTMLTextAreaElement).value || el.textContent || '').trim()
  )
}

async function openNote(ctx: Context, view: Surface, check: () => Promise<void>) {
  if (!view.identity || view.login !== 'logged_in' || ctx.origin !== 'https://www.xiaohongshu.com') {
    throw Error('无法核对本人账号或当前页面')
  }

  await check()
  const choose = () => ctx.guest.executeJavaScript('(' + chooseNote.toString() + ')()')
  let target = await choose()

  if (!target && !ctx.binding.local) {
    await recoverRead(ctx, 'post', view, ctx.guest.getURL(), check)
    await check()
    target = await choose()
  }

  if (!target) {
    throw Error('未找到可安全打开的普通笔记')
  }

  const ready = await waitUntil(
    ctx,
    async () =>
      new URL(ctx.guest.getURL()).pathname === target &&
      (await observe(ctx)).identity === view.identity &&
      ctx.guest.executeJavaScript('Boolean(document.querySelector("#noteContainer,.note-detail,.note-container"))')
  )

  if (!ready) {
    throw Error('未核实笔记内容，停止后续操作')
  }

  return '已核对账号、笔记路径和详情区'
}

function chooseNote() {
  for (const card of document.querySelectorAll('section.note-item')) {
    if (card.closest('[data-ad],[data-sponsored],.ad-item,form') || card.querySelector('.ad-tag,.live-tag')) {
      continue
    }

    for (const link of card.querySelectorAll<HTMLAnchorElement>('a.cover[href],a[href*="/explore/"]')) {
      const r = link.getBoundingClientRect()

      if (
        link.origin !== location.origin ||
        !/^\/explore\/[\w-]{8,80}$/.test(link.pathname) ||
        link.hasAttribute('download') ||
        !r.width ||
        !r.height ||
        !link.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2))
      ) {
        continue
      }

      const path = link.pathname
      link.click()

      return path
    }
  }

  return ''
}

async function searchSite(ctx: Context, keyword: string, check: () => Promise<void>, view: Surface, url: string) {
  const page = new URL(ctx.guest.getURL())
  let target: URL
  let ticket: string | undefined

  if (page.origin === 'https://www.xiaohongshu.com') {
    target = new URL('/search_result', page)
    target.searchParams.set('keyword', keyword)
  } else {
    const discover = () =>
      discoverEntries(
        {
          guest: ctx.guest,
          origin: ctx.origin,
          site: ctx.binding.site,
          assertCurrent: ctx.guard
        },
        true
      )

    let { entries } = await discover()

    if (entries.length !== 1 && !ctx.binding.local) {
      const choice = await analyzePage(
        ctx.guest,
        ctx.api,
        ctx.binding,
        check,
        url,
        'search',
        view.identity,
        !!ctx.visual,
        ctx.progress,
        entries
      )

      if (!choice?.ticket) {await applyHint(ctx.guest, url, choice?.next, check)}

      await check()
      const live = (await discover()).entries
      const chosen = choice?.ticket && Number.isInteger(choice.index) ? entries[choice.index] : undefined

      if (chosen) {
        entries = live.filter(item => sameEntry(item, chosen))
        ticket = choice?.ticket
      } else {
        entries = live
      }
    }

    if (entries.length !== 1) {
      throw Error('未找到唯一的公开搜索表单，请先在平台页使用学习搜索')
    }

    target = new URL(entries[0].path, page.origin)
    target.searchParams.set(entries[0].parameter, keyword)
  }

  await check()

  if (target.origin !== ctx.origin) {
    throw Error('搜索目标已离开当前网站')
  }

  await ctx.guest.loadURL(target.href)

  const ready = await waitUntil(ctx, async () => {
    const now = new URL(ctx.guest.getURL())
    const [key] = target.searchParams.keys()

    if (now.pathname !== target.pathname || now.searchParams.get(key) !== keyword) {
      return false
    }

    return ctx.guest.executeJavaScript(
      'Boolean(document.querySelector("article,[role=listitem],.note-item,.search-result,.empty-container,.search-empty"))'
    )
  })

  if (ticket) {
    await ctx.check()
    await ctx.api('/worker/web-observe', { ...ctx.binding, task: 'search', ticket, ok: ready })
  }

  if (!ready) {
    throw Error('没有核对到搜索词及结果区')
  }

  return '已核对搜索词与结果区'
}

function noteAction(part: string, site: string, steps: Goal[]): Goal | undefined {
  if (
    site === 'xiaohongshu' &&
    /^(?:随便|任意|随机)?(?:打开|进入|点开|选)(?:任意|随机|随便)?(?:一篇|一个|个|篇|第一篇)?(?:帖子|笔记)$/.test(part)
  ) {
    return { kind: 'post', name: '打开一篇普通笔记' }
  }

  if (
    site === 'xiaohongshu' &&
    (/^(?:打开|点击|展开|找到并点击)评论(?:按钮|框|输入框|入口)?$/.test(part) ||
      (/^并?点击(?:它)?$/.test(part) && steps.at(-1)?.kind === 'locate' && /^评论/.test(steps.at(-1)!.name)))
  ) {
    return { kind: 'comment', name: '打开空评论框' }
  }
}

function controlGoal(step: Goal, view: Surface, url: string, site: string) {
  const comment =
    site === 'xiaohongshu' && (step.kind === 'comment' || (step.kind === 'locate' && /^评论/.test(step.name)))

  if (
    comment &&
    (!view.identity ||
      view.login !== 'logged_in' ||
      !/^\/(explore|search_result)\/[\w-]+\/?$/.test(new URL(url).pathname))
  ) {
    throw Error('请先打开本人已登录的小红书笔记详情')
  }

  const task = comment
    ? 'comment'
    : step.kind === 'login' || (step.kind === 'locate' && /^登录/.test(step.name))
      ? 'login'
      : Object.keys(labels).find(k => labels[k].includes(step.name)) || 'navigation'

  const kind = comment ? 'comment' : task === 'login' ? 'login' : 'links'
  const req = { kind, url } as const

  return { comment, task, req }
}
