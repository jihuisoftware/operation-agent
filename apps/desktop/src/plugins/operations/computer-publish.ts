import type { BrowserExecution } from './browser-execution'
import { SCRIPT_MS } from './browser-timeouts'
import type { BrowserTrace } from './browser-trace'
import { checkPublishResult, requirePublishLayout } from './publish-layout'
import type { Api, BrowserCommand, Guest } from './types'

interface Decision {
  action: 'click' | 'upload' | 'title' | 'body' | 'submit' | 'scroll_up' | 'scroll_down' | 'wait' | 'stop'
  x?: number
  y?: number
}

interface VisualIO {
  guest: Guest
  api: Api
  page: (operation: string, data: Record<string, unknown>) => Promise<any>
  ready: (phase: string, data?: Record<string, any>) => Promise<unknown>
  execution: BrowserExecution
  trace: BrowserTrace
  worker?: string
  sleep?: (ms: number) => Promise<unknown>
}

async function capturePublishPage({ page, guest, execution }: VisualIO) {
  const view = await page('visual-viewport', {})

  const screenshot = await execution.wait(async () => {
    if (!guest.capturePage) { throw new Error('运营窗口不支持截图') }
    const image = await guest.capturePage()

    for (const width of [1100, 800, 600]) {
      const data = image.resize({ width: Math.min(width, view.width) }).toDataURL()

      if (data.length <= 1_500_000) { return data }
    }

    throw new Error('网页截图超过视觉模型输入上限')
  }, SCRIPT_MS, true, '读取运营网页截图')

  const afterCapture = await page('visual-viewport', {})

  if (view.url !== afterCapture.url || view.width !== afterCapture.width || view.height !== afterCapture.height) {
    return null
  }

  return { view, screenshot }
}

function checkDecision(action: Decision['action'], completed: Set<string>) {
  if (completed.has(action) || (action === 'submit' && !completed.has('upload'))) {
    throw new Error('视觉模型请求重复上传、填稿或过早提交')
  }
}

export async function computerPublish(command: BrowserCommand, io: VisualIO) {
  const { execution, page, api, worker, trace, ready } = io
  const sleep = io.sleep ?? (ms => new Promise(resolve => setTimeout(resolve, ms)))
  const content = command.payload.content
  const completed = new Set<string>()
  let feedback = ''

  for (let turn = 1; turn <= 20; turn++) {
    const capture = await capturePublishPage(io)

    if (!capture) {
      feedback = '截图期间窗口发生变化，已重新观察'

      continue
    }

    const { view, screenshot } = capture

    const decision = await api<Decision>('/worker/publish-decision', {
      command_id: command.id, worker, turn, screenshot, completed: [...completed], feedback
    })

    execution.assert()
    const { action } = decision

    if (action === 'stop') { throw new Error('视觉模型无法确认下一步，已停止发布') }

    if (action === 'wait') {
      await sleep(800)

      continue
    }

    checkDecision(action, completed)

    const data: Record<string, unknown> = { ...content, view, action, x: decision.x, y: decision.y }

    if (action === 'upload') {
      data.assets = await Promise.all(content.asset_ids.map((id: string) => api('/assets/' + encodeURIComponent(id))))
    }

    if (action === 'submit') {
      data.publish_layout = requirePublishLayout(await ready('publish', content))
      const target = await page('visual-check-submit', data)
      checkPublishResult(target)

      if (!target.done) {
        feedback = '请重新定位红色发布按钮'

        continue
      }
    }

    const result = await trace.step(action === 'submit' ? 'submit' : 'visual_' + action, async () => {
      const response = await page(action === 'submit' ? 'visual-submit' : 'visual-act', data)

      checkPublishResult(response)

      return response
    })

    feedback = result.feedback

    if (action === 'submit') {
      if (!result.done) { throw new Error(feedback) }

      return
    }

    if (result.done && ['upload', 'title', 'body'].includes(action)) { completed.add(action) }

    if (result.done && action === 'upload') { await ready('assets-settled', content) }
    await sleep(250)
  }

  throw new Error('视觉发布达到步数上限，已停止')
}
