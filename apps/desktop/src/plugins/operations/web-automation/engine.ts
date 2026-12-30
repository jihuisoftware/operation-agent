import type { BrowserExecution } from '../browser-execution'
import { workerRequestTimeout } from '../browser-timeouts'
import type { SearchEntry } from '../search-lesson-reader'
import type { Api, BrowserCommand, Guest, OperationsState } from '../types'

import { type Candidate, type Inspection, type Surface } from './controls'
import { afterPaint, area, type Progress, type Resolution, resolveWithFallback } from './fallback'
import { applyHint, PageRecovery } from './recovery'
import { current, digest, inspect } from './surface'

export const labels: Record<string, string[]> = {
  recovery: ['网页恢复'],
  notifications: [
    '通知',
    '消息通知',
    '通知中心',
    '互动通知',
    '评论通知',
    '互动消息',
    '消息中心',
    '消息',
    '站内通知',
    '通知消息'
  ],
  creator: ['创作中心', '创作者中心', '创作者服务中心', '创作平台', '创作后台'],
  activity: ['活动', '赛事活动', '活动中心', '热门活动'],
  manager: ['作品管理', '内容管理', '笔记管理', '稿件管理'],
  home: ['首页', '发现', '主页'],
  profile: ['我的主页', '个人主页', '个人中心', '我'],
  help: ['帮助中心', '帮助', '常见问题'],
  analytics: ['数据中心', '数据分析', '数据看板', '数据概览'],
  search: ['搜索', '站内搜索'],
  reply: ['评论', '评论和@', '评论与回复', '评论我的', '收到的评论', '我的评论与回复', '评论提醒'],
  reaction: ['赞', '赞同与喜欢', '赞和收藏', '收到的赞', '赞我的', '点赞通知', '赞与收藏', '赞和转发'],
  mention: ['提到我的', '提及我的', '@我', '@我的', '@我的微博', '提到我的微博'],
  follow: ['新增关注', '新增粉丝', '新粉丝', '关注我的', '关注通知', '新的关注'],
  editor: ['上传图文', '图文上传', '发布图文页', '图文', '上传图片'],
  comment: ['评论输入提示', '空评论输入框', '评论图标'],
  login: ['登录', '登录/注册', '去登录', '立即登录', '请登录', '账号登录', '注册/登录', '登录注册', 'LogIn', 'SignIn']
}
export interface Binding {
  site: string
  worker: string
  command_id?: string
  version: number
  generation?: number
  local?: boolean
}

interface Option {
  name: string
  role: Candidate['role']
  key: string
}
export interface Pick {
  target: Candidate
  name: string
  method: string
  finish: (ok: boolean) => Promise<void>
}
type Check = () => Promise<void>

interface AccessibleBox {
  name: string
  x: number
  y: number
  w: number
  h: number
}

async function namesFromAX(guest: Guest, url: string, items: Candidate[], capture?: (ax: AccessibleBox[]) => void) {
  const bridge = window.hermesDesktop?.operationsAX

  if (!bridge || !guest.getWebContentsId) {
    return items
  }

  const ax = await bridge(guest.getWebContentsId(), url).catch(() => [])
  current(guest, url)
  capture?.(ax)

  return items.map(c => {
    const hits = ax.filter(
      n => Math.abs(n.x - c.x) < 2 && Math.abs(n.y - c.y) < 2 && Math.abs(n.w - c.w) < 2 && Math.abs(n.h - c.h) < 2
    )

    return hits.length === 1 ? { ...c, name: hits[0].name.replace(/\s/g, '') } : c
  })
}

function loginLabel(name: string) {
  return /^(?:(?:立即|请|账号|去|点击|点此|快捷|用户|会员|免费|欢迎|请先)?登[录陆](?:[/／·|或与]?注册|账号|平台|入口|后查看)?|注册[/／·|或]?登录|login|signin)$/i.test(
    name
  )
}

export function matchIndex(items: Candidate[], task: string, goal: string) {
  if (task === 'login') {
    const matches = items.flatMap((c, i) => (loginLabel(c.name) ? [i] : []))

    return matches.length === 1 ? matches[0] : -1
  }

  const aliases = labels[task] || [goal]

  for (const name of [goal, ...aliases]) {
    const hits = items.flatMap((c, i) => (c.name === name ? [i] : []))

    if (hits.length) {
      return hits.length === 1 ? hits[0] : -1
    }
  }

  const hits = items.flatMap((c, i) =>
    aliases.some(a => a.length > 1 && c.name.includes(a) && c.name.length <= a.length + 5) ? [i] : []
  )

  return hits.length === 1 ? hits[0] : -1
}

function suitable(name: string) {
  return (
    name.length > 0 &&
    name.length <= 32 &&
    !/密码|验证码|私信|支付|提交|发送|^发布$|https?:|@[\w.-]+\.|\d{6}/i.test(name)
  )
}

async function choicesFor(candidates: Candidate[], options: Candidate[]) {
  const identities = options.map((c, i) => JSON.stringify([c.role, c.name, candidates[i].name, c.path]))

  return Promise.all(
    options.map(async (c, i) => {
      const repeated = identities.indexOf(identities[i]) !== identities.lastIndexOf(identities[i])
      const fingerprint = JSON.parse(identities[i])

      if (repeated) {
        fingerprint.push([c.x, c.y, c.w, c.h])
      }

      return { name: c.name, role: c.role, key: await digest(fingerprint) }
    })
  )
}

function allowedChoice(choices: Option[], index: number, task: string, raw: Candidate) {
  const item = choices[index]

  if (!suitable(item.name) || choices.filter(other => other.key === item.key).length !== 1) {
    return false
  }

  if (task === 'login' && !raw.name && !loginLabel(item.name)) {
    return false
  }

  return true
}

async function confirmName(guest: Guest, request: Inspection, target: Candidate, name: string) {
  if (target.name === name) {
    return
  }

  const [live] = await namesFromAX(guest, request.url, [target])

  if (
    live.name !== name ||
    (request.kind === 'login' && !loginLabel(name)) ||
    (request.kind === 'links' &&
      /登录|退出|删除|提交|发送|转发|回复|关注|私信|点赞|购买|支付|报名|注册|发布|下载|授权|上传|收藏|邀请|举报|投票/.test(
        name
      ))
  ) {
    throw Error('无障碍名称已变化或不属于普通导航，未点击')
  }
}

interface Analysis {
  guest: Guest
  api: Api
  binding: Binding
  check: Check
  request: Inspection
  snapshot: Surface
  task: string
  goal: string
  actor: string
  method: string
  local: number
  choices: Option[]
  candidates: Candidate[]
  ax: number
  skip: Candidate[]
  visual: boolean
  progress?: Progress
  previousChoices?: string
}

async function requestAnalysis(input: Analysis) {
  const {
    guest,
    api,
    binding,
    check,
    request,
    snapshot,
    task,
    goal,
    actor,
    method,
    local,
    choices,
    candidates,
    ax,
    skip,
    visual,
    progress
  } = input

  const here = new URL(request.url)
  const key = await digest([1, here.origin, here.pathname.replace(/\/[a-f0-9_-]{8,}/gi, '/:id'), actor, task, goal])

  const validate = async () => {
    await check()
    current(guest, request.url)
  }

  await validate()

  const body = {
    ...binding,
    task,
    key,
    request: crypto.randomUUID(),
    goal,
    method,
    local,
    choices,
    summary: {
      ...snapshot.counts,
      landmarks: snapshot.landmarks,
      ax,
      failed: skip.length,
      areas: candidates.map(c => area(c, snapshot))
    },
    ask: method !== 'manual'
  }

  const read = () => inspect(guest, request)

  if (local < 0 && input.previousChoices === JSON.stringify(choices)) {return {index:-1, method:'none'} as Resolution}

  const result: Resolution = binding.local
    ? { method, index: local }
    : await resolveWithFallback({ guest, api, body, snapshot, read, check: validate, visual, progress })

  await validate()

  return result
}

function tried(items: Candidate[], item: Candidate) {
  return items.some(s => s.name === item.name && s.role === item.role && s.path === item.path)
}

function makePick(input: Analysis, target: Candidate, name: string, result: Resolution): Pick {
  const { api, binding, task } = input

  return {
    target,
    name,
    method: result.method,
    finish: async (ok: boolean) => {
      if (!binding.local) {
        await api('/worker/web-observe', { ...binding, task, ticket: result.ticket, ok })
      }
    }
  }
}

async function probePoint(input: Analysis, result: Resolution) {
  const { guest, request, snapshot, check, task, goal, skip, progress } = input
  const { point } = result

  if (!point || point.length !== 2 || point.some(n => !Number.isInteger(n) || n < 0 || n > 999)) {
    return null
  }

  await check()
  const now = await inspect(guest, request)

  if (now.visualBlocked || JSON.stringify(now) !== JSON.stringify(snapshot)) {
    throw Error('视觉分析期间网页发生变化，未点击')
  }

  const view = await inspect(guest, { ...request, probe: point })
  const [target] = view.controls

  if (
    !target ||
    view.controls.length !== 1 ||
    view.privatePage ||
    target.selected ||
    !suitable(target.name) ||
    tried(skip, target)
  ) {
    return null
  }

  if (matchIndex([target], task, goal) !== 0) {
    progress?.('截图位置与本地控件用途不一致，未点击')

    return null
  }

  const receipt = await requestAnalysis({
    ...input,
    visual: false,
    method: 'dom',
    local: 0,
    choices: await choicesFor([target], [target]),
    candidates: [target]
  })

  if (receipt.index !== 0 || !receipt.ticket) {
    return null
  }

  progress?.('视觉位置已与本地控件核对')

  return makePick(input, target, target.name, { ...receipt, method: 'vision' })
}

async function resolvePick(input: Analysis, result: Resolution) {
  const { guest, request, choices, candidates, binding, method, local } = input

  if (result.index === -1 && result.method === 'vision' && result.point) {
    return probePoint(input, result)
  }

  if (
    !Number.isInteger(result.index) ||
    result.index < 0 ||
    result.index >= choices.length ||
    (!binding.local && !result.ticket)
  ) {
    return null
  }

  const target = candidates[result.index]
  const name = choices[result.index].name
  await confirmName(guest, request, target, name)

  if (method === 'manual' && result.index !== local) {
    throw Error('示范目标不一致')
  }

  return makePick(input, target, name, result)
}

async function recoverAX(
  guest: Guest,
  request: Inspection,
  snapshot: Surface,
  boxes: AccessibleBox[],
  task: string,
  goal: string,
  skip: Candidate[]
) {
  if (!snapshot.viewport || !['login', 'links'].includes(request.kind)) {
    return
  }

  const { width, height } = snapshot.viewport

  const matches = boxes.filter(item =>
    task === 'login' ? loginLabel(item.name) : [goal, ...(labels[task] || [])].includes(item.name)
  )

  if (matches.length !== 1) {
    return
  }

  const box = matches[0]
  const x = Math.floor(((box.x + box.w / 2) * 1000) / width)
  const y = Math.floor(((box.y + box.h / 2) * 1000) / height)

  if (![x, y].every(n => Number.isInteger(n) && n >= 0 && n <= 999)) {
    return
  }

  const view = await inspect(guest, { ...request, probe: [x, y] })
  const [target] = view.controls

  if (!target || target.selected || tried(skip, target) || target.name !== box.name) {
    return
  }

  return target
}

export async function selectControl(
  guest: Guest,
  api: Api,
  binding: Binding,
  check: Check,
  request: Inspection,
  task: string,
  goal: string,
  actor: string,
  preferred?: Candidate,
  skip: Candidate[] = [],
  visual = false,
  progress?: Progress,
  previousChoices?: string
): Promise<Pick | null> {
  await check()
  current(guest, request.url)
  const snapshot = await inspect(guest, request)

  if (snapshot.privatePage) {
    throw Error('登录、验证或已有输入的页面仅允许人工操作')
  }

  const candidates = snapshot.controls
    .filter(c => (!c.selected || request.kind === 'tabs') && !tried(skip, c))
    .slice(0, 40)

  let local = matchIndex(candidates, task, goal)
  let method = preferred ? 'manual' : request.kind === 'comment' ? 'mouse' : 'dom'
  let options = candidates
  let boxes: AccessibleBox[] = []

  if (preferred) {
    local = candidates.findIndex(c => JSON.stringify(c) === JSON.stringify(preferred))

    if (local < 0) {
      throw Error('示范目标已变化')
    }
  } else if (local < 0) {
    progress?.('DOM 未能唯一定位 · 正在检查无障碍树')
    options = await namesFromAX(guest, request.url, candidates, n => {
      boxes = n
    })

    if (!candidates.length) {
      const found = await recoverAX(guest, request, snapshot, boxes, task, goal, skip)

      if (found) {
        candidates.push(found)
        options = [found]
      }
    }

    local = matchIndex(options, task, goal)

    if (local >= 0) {
      method = 'ax'
    }
  }

  const choices = await choicesFor(candidates, options)
  const allowed = choices.flatMap((_, i) => (allowedChoice(choices, i, task, candidates[i]) ? [i] : []))

  if (preferred && !allowed.includes(local)) {
    throw Error('示范入口无法唯一核对')
  }

  if (!allowed.includes(local)) {
    progress?.(
      binding.local
        ? '普通模式 · 本地未找到唯一入口，未调用模型'
        : '本地未能唯一定位 · 核查经验和结构模型（' + allowed.length + ' 个候选）'
    )
  }

  const input: Analysis = {
    guest,
    api,
    binding,
    check,
    request,
    snapshot,
    task,
    goal,
    actor,
    method,
    local: allowed.indexOf(local),
    choices: allowed.map(i => choices[i]),
    candidates: allowed.map(i => candidates[i]),
    ax: boxes.length,
    skip,
    visual,
    progress,
    previousChoices
  }

  const result = await requestAnalysis(input)

  if (!preferred && !previousChoices && result.index === -1 && !result.point &&
      await applyHint(guest, request.url, result.next, check)) {
    progress?.('已按建议调整页面，重新核对目标')

    return selectControl(guest, api, binding, check, request, task, goal, actor, undefined, skip, visual, progress, JSON.stringify(input.choices))
  }

  return resolvePick(input, result)
}

export async function analyzePage(
  guest: Guest,
  api: Api,
  binding: Binding,
  check: Check,
  url: string,
  task: string,
  actor: string,
  visual: boolean,
  progress?: Progress,
  entries: SearchEntry[] = []
) {
  if (binding.local) {
    return
  }

  await check()
  current(guest, url)
  const request = { kind: 'links' as const, url }
  const view = await inspect(guest, request)

  if (view.privatePage) {
    throw Error('当前页面需要人工核实，未外发网页')
  }

  let count = 0
  await namesFromAX(guest, url, view.controls, n => {
    count = n.length
  })
  progress?.('本地与无障碍树证据不足 · 请求模型分析网页结构')

  const choices: Option[] = await Promise.all(
    entries.map(async entry => ({
      role: 'input' as const,
      name: (entry.path.split('/').length > 2 ? '栏目搜索' : '站内搜索') + '（' + entry.parameter + '）',
      key: await digest(['search', entry.path, entry.parameter])
    }))
  )

  return requestAnalysis({
    guest,
    api,
    binding,
    check,
    request,
    snapshot: view,
    task,
    goal: task,
    actor,
    method: 'dom',
    local: -1,
    choices,
    candidates: [],
    ax: count,
    skip: [],
    visual,
    progress
  })
}

export async function mouse(guest: Guest, request: Inspection, target: Candidate, check: Check) {
  const point = async () => {
    await check()
    current(guest, request.url)
    const p = await inspect<{ x: number; y: number }>(guest, { ...request, target, action: 'point' })
    const zoom = guest.getZoomFactor()

    if (!Number.isFinite(zoom) || zoom <= 0 || !Number.isFinite(p.x) || !Number.isFinite(p.y) || p.x < 0 || p.y < 0) {
      throw Error('控件坐标无效')
    }

    return { x: Math.round(p.x * zoom), y: Math.round(p.y * zoom) }
  }

  await afterPaint(guest)
  const before = await point()
  await guest.sendInputEvent({ type: 'mouseMove', ...before })
  const after = await point()

  if (before.x !== after.x || before.y !== after.y) {
    throw Error('悬停后目标已移动，未点击')
  }

  const click = { ...after, button: 'left' as const, clickCount: 1 }
  await guest.sendInputEvent({ type: 'mouseDown', ...click })
  await guest.sendInputEvent({ type: 'mouseUp', ...click })
}

export class WebStrategy {
  readonly recovery: PageRecovery
  private tried = new Set<string>()
  private results = new Map<string, Pick>()
  private aliases = new Map<string, string>()
  alias(task: string) {
    return this.aliases.get(task)
  }
  constructor(
    private execution: BrowserExecution,
    private api: Api,
    private worker: string,
    readonly site: string
  ) {
    this.recovery = new PageRecovery(execution, this.call, worker, site)
  }
  private call: Api = (path, body) =>
    this.execution.wait(() => this.api(path, body), workerRequestTimeout(path), false, '核对网页操作经验')

  private validatePage(url: string, kind: Inspection['kind']) {
    const here = new URL(url)

    if (kind === 'tabs') {
      const valid =
        this.site === 'weibo'
          ? ['weibo.com', 'www.weibo.com'].includes(here.hostname) &&
            /^\/(at|comment|like|message|notification|fans)/.test(here.pathname)
          : this.site === 'zhihu'
            ? here.origin === 'https://www.zhihu.com' && here.pathname === '/notifications'
            : here.origin === 'https://www.xiaohongshu.com' && here.pathname === '/notification'

      if (!valid) {
        throw Error('通知页地址已变化')
      }
    }
  }
  async recover(task: string, kind: Inspection['kind'], actor: string, check: Check) {
    const { guest, command } = this.execution
    const url = guest.getURL()
    const key = task + '|' + url
    this.validatePage(url, kind)

    if (this.tried.has(key) || this.execution.dispatchState === 'submission_started') {
      return null
    }

    this.tried.add(key)

    let visual = false

    const protect = async () => {
      this.execution.assert()

      if (this.execution.dispatchState === 'submission_started') {
        throw Error('已开始提交，只允许核验')
      }

      const state = await this.call<OperationsState>('/policy')
      visual = kind !== 'editor' && state.policy.web_visual_controls === true

      if (
        state.version !== command.payload.policy_version ||
        state.policy.publish_method !== 'hybrid' ||
        state.web_held ||
        state.policy.paused ||
        !state.policy.enabled ||
        (state.run_epoch !== undefined && state.run_epoch !== command.payload.run_epoch)
      ) {
        throw Error('操作规则或网页归属已变化')
      }

      await check()
      this.execution.assert()
    }

    const binding = {
      site: this.site,
      worker: this.worker,
      command_id: command.id,
      version: command.payload.policy_version
    }

    const request = { kind, url }
    await protect()

    const pick = await selectControl(
      guest,
      this.call,
      binding,
      protect,
      request,
      task,
      labels[task][0],
      actor,
      undefined,
      [],
      visual
    )

    if (!pick) {
      return null
    }

    const tabNames: Record<string, RegExp> = {
      reply: /评论|回复/,
      mention: /提及|提到|@/,
      reaction: /赞|喜欢|收藏/,
      follow: /新增关注|新粉丝|新增粉丝|关注我|关注通知|粉丝通知/
    }

    if (kind === 'tabs' && (!tabNames[task]?.test(pick.name) || /^(回复|关注|点赞|收藏|评论此帖)$/.test(pick.name))) {
      return null
    }

    if (kind === 'tabs' && this.site === 'weibo' && pick.target.path) {
      const paths: Record<string, string> = { reply: '/comment/inbox', mention: '/at/weibo', reaction: '/like/inbox' }

      if (paths[task] !== pick.target.path) {
        return null
      }
    }

    if (kind === 'inbox-tab' && !tabNames[task]?.test(pick.name)) {
      return null
    }

    if (
      kind === 'inbox' &&
      !/通知|提醒|互动消息|消息中心|^消息$|^互动管理$|^评论管理$|^互动$|^notifications?$/i.test(pick.name)
    ) {
      return null
    }

    this.results.set(task, pick)
    this.aliases.set(task, pick.name)

    if (!pick.target.selected && kind.startsWith('inbox') && pick.target.role === 'link') {
      await protect()
      await this.execution.wait(
        () => inspect(guest, { ...request, target: pick.target, action: 'open' }),
        15000,
        true,
        '核对并进入通知栏目'
      )
    } else if (!pick.target.selected) {
      await this.execution.wait(() => mouse(guest, request, pick.target, protect), 15000, true, '混合模式核对并点击')
    }

    return pick.name
  }
  async verify(task: string, ok: boolean) {
    const pick = this.results.get(task)

    if (!pick) {
      return
    }

    this.results.delete(task)

    try {
      await pick.finish(ok)
    } catch {
      this.execution.assert()
    }
  }
}

export function strategyFor(command: BrowserCommand, execution: BrowserExecution, api: Api, worker?: string) {
  if (!worker || command.web_method !== 'hybrid') {
    return undefined
  }

  if (command.payload.readonly_inventory === 'site_notifications' || command.payload.source === 'site_reply') {
    return new WebStrategy(execution, api, worker, command.payload.platform)
  }

  const site =
    command.payload.readonly_inventory === 'weibo_notifications'
      ? 'weibo'
      : command.payload.readonly_inventory === 'zhihu_notifications' || command.payload.platform === 'zhihu'
        ? 'zhihu'
        : 'xiaohongshu'

  return new WebStrategy(execution, api, worker, site)
}
