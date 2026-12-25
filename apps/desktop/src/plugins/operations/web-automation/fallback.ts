import type { Api, Guest } from '../types'

import type { Candidate, Probe, Surface } from './controls'

export interface Resolution {
  index: number
  method: string
  ticket?: string
  next?: string
  point?: Probe
}

export type Progress = (message: string) => void
type Check = () => Promise<void>

const hints: Record<string, string> = {
  menu: '可先展开头像或导航菜单再试',
  scroll: '可滚动页面让目标出现在视口中',
  wait: '页面可能仍在加载',
  manual: '需手动核对网页',
  login: '可能需要先登录，请在网页内核实',
  list: '页面可能有列表，未核实具体条目',
  fields: '页面可能有表单，未读取内容',
  signed: '有已登录迹象，仍需核对账号',
  unavailable: '模型服务不可用或返回格式无效'
}

export function area(c: Candidate, view: Surface) {
  const { width, height } = view.viewport ?? { width: 0, height: 0 }

  const x = (c.x + c.w / 2) / width,
    y = (c.y + c.h / 2) / height

  if (!(x >= 0 && y >= 0 && x < 1 && y < 1)) {
    return '屏外'
  }

  return ['左上', '上方', '右上', '左侧', '中部', '右侧', '左下', '下方', '右下'][
    Math.floor(y * 3) * 3 + Math.floor(x * 3)
  ]
}

// A navigation can finish before Chromium has committed a frame for hit testing or capture.
export async function afterPaint(guest: Guest) {
  await guest.executeJavaScript(`new Promise(resolve=>{
    const fallback=setTimeout(()=>resolve(false),350)
    requestAnimationFrame(()=>requestAnimationFrame(()=>{clearTimeout(fallback);resolve(true)}))
 })`)
}

export async function guardedScreenshot(guest: Guest, initial: Surface, read: () => Promise<Surface>, check: Check) {
  if (!guest.capturePage) {
    throw Error('当前窗口不支持截图')
  }

  const validate = async (phase: string) => {
    await check()
    const now = await read()

    if (now.privatePage || now.visualBlocked || JSON.stringify(now) !== JSON.stringify(initial)) {
      throw Error(phase + '网页发生变化或出现敏感信息，已丢弃')
    }
  }

  await afterPaint(guest)
  await validate('截图前')

  const image = await guest.capturePage().catch(async (error: unknown) => {
    if (!/UnknownVizError|frame (?:is )?not ready|EMPTY_BITMAP/i.test(String(error))) {throw error}
    await afterPaint(guest)
    await validate('重新截图前')

    return guest.capturePage!()
  })

  const screenshot = image.resize({ width: 900 }).toDataURL()
  await validate('截图后')

  return { screenshot, visual_consent: true }
}

interface Input {
  guest: Guest
  api: Api
  body: Record<string, unknown>
  snapshot: Surface
  read: () => Promise<Surface>
  check: Check
  visual: boolean
  progress?: Progress
}

export async function resolveWithFallback({ guest, api, body, snapshot, read, check, visual, progress }: Input) {
  const send = (data: Record<string, unknown>) => api<Resolution>('/worker/web-resolve', data)
  let result = await send(body)

  if (result.method === 'memory') {
    progress?.('复用已核验的操作经验')
  }

  if (result.method !== 'model') {
    return result
  }

  const report = (label: string, answer: Resolution) => {
    const hint = answer.next && hints[answer.next]
    progress?.(
      label +
        ' · ' +
        (answer.point
          ? '已找到位置，正在本地核对控件'
          : answer.index >= 0
            ? '已选出候选，正在本地复核'
            : hint || '未找到唯一目标')
    )
  }

  report('结构模型', result)

  if (result.index !== -1) {
    return result
  }

  if (!visual) {
    progress?.('视觉分析已跳过 · 未授权本轮截图')

    return result
  }

  if (snapshot.visualBlocked || !guest.capturePage) {
    progress?.('视觉分析已跳过 · 当前页含敏感区域或窗口不支持截图')

    return result
  }

  const structureHint = result.next
  const data = await guardedScreenshot(guest, snapshot, read, check)
  result = await send({ ...body, ...data })
  report(result.method === 'memory' ? '已复用经验' : '视觉模型', result)

  return result.index < 0 && !result.point && ['none', 'unavailable', undefined].includes(result.next)
    ? { ...result, next: structureHint } : result
}
