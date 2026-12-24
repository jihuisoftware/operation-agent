import { type BrowserExecution } from './browser-execution'
import type { BrowserTrace } from './browser-trace'
import { BrowserReadinessError } from './browser-wait'
import { computerPublish } from './computer-publish'
import { checkPublishResult, requirePublishLayout } from './publish-layout'
import type { Api, BrowserCommand, Guest, Policy } from './types'

export class UploadNotReadyError extends Error {}

interface PublishIO {
  guest: Guest
  execution: BrowserExecution
  api: Api
  navigate: (url: string) => Promise<void>
  clickLabel: (label: string) => Promise<void>
  page: (operation: string, data: Record<string, unknown>) => Promise<any>
  ready: (phase: string, data?: Record<string, any>) => Promise<unknown>
  trace: BrowserTrace
  worker?: string
  check?: () => Promise<void>
  visualFallback?: boolean
  sleep?: (ms: number) => Promise<unknown>
}

export async function publishPost(command: BrowserCommand, method: Policy['publish_method'], io: PublishIO) {
  const { api, navigate, clickLabel, page, ready, trace, sleep } = io
  const content = command.payload.content
  const editor = 'https://creator.xiaohongshu.com/publish/publish?source=official'

  const waitForImages = async () => {
    try { await ready('assets-settled', content) }
    catch (error) {
      if (error instanceof BrowserReadinessError && error.code === 'PAGE_NOT_READY') {
        throw new UploadNotReadyError('等待图片上传或处理超时，本次未点击发布')
      }

      throw error
    }
  }

  const upload = async () => {
    const assets = await Promise.all(content.asset_ids.map((id: string) => api(`/assets/${encodeURIComponent(id)}`)))
    await page('upload', { assets })
    await waitForImages()
    await ready('post')

    return { image_count: assets.length }
  }

  const fill = async () => {
    await page('dismiss-image-tip', {})
    await page('fill-post', content)
    await waitForImages()

    return page('validate-post', {...content, report_upload_pending:true})
  }

  const submit = async () => {
    // A local preview may briefly appear before the platform starts processing the image.
    for (let attempt = 0; attempt < 3; attempt++) {
      await page('dismiss-image-tip', {})
      await waitForImages()

      let layout: string

      try { layout = requirePublishLayout(await ready('publish', content)) }
      catch (error) {
        if (error instanceof BrowserReadinessError && attempt > 0) {throw new UploadNotReadyError('图片仍在处理，本次未点击发布')}
        throw error
      }

      // Only the non-clicking validation may repeat under the single-consumption protocol.
      const result = await commitReady(layout)
      checkPublishResult(result)

      if (result.state !== 'upload_pending' || result.submitted !== false) {return result}
      await (sleep || (ms => new Promise(resolve => setTimeout(resolve, ms))))(500)
    }

    throw new UploadNotReadyError('图片仍在处理，本次未点击发布')
  }

  async function commitReady(layout: string) {
    const data = { ...content, report_upload_pending: true, publish_layout: layout }

    if (!command.write_attempt) { return page('commit-post', data) }
    const check = await page('validate-post', data)
    checkPublishResult(check)

    if (check.state === 'upload_pending' && check.submitted === false) { return check }
    const result = await page('commit-post', data)

    if (result.state === 'upload_pending') { throw new Error('领取许可后图片状态变化，请核对原动作') }

    return result
  }

  if (method === 'computer_use') {
    await navigate(editor)
    await computerPublish(command, io)
  } else {
    const hybrid = method === 'hybrid' ? io.execution.strategy : undefined

    const visual = await trace.step('open_editor', async () => {
      await navigate(editor)

      if (!hybrid) {
        await clickLabel('上传图文')
        await ready('upload')

        return false
      }

      const isReady = async (phase: string) =>
        (await page('ready', { phase, payload: { label: '上传图文' } })).ready === true

      if (await isReady('label')) {
        await clickLabel('上传图文')
      } else if (!(await isReady('upload'))) {
        const selected = await hybrid.recover('editor', 'editor', command.payload.account_id, async () => {
          await io.check?.()
          await page('notification-check', {})
        })

        if (!selected && io.visualFallback) {
          await io.check?.()

          return true
        }
      }

      try {
        await ready('upload')
        await hybrid.verify('editor', true)
      } catch (error) {
        await hybrid.verify('editor', false)

        if (io.visualFallback && error instanceof BrowserReadinessError && error.code === 'PAGE_NOT_READY') {
          await io.check?.()

          return true
        }

        throw error
      }

      return false
    })

    // Once upload begins, never restart a publication through another engine.
    if (visual) {
      await computerPublish(command, io)

      return
    }

    await trace.step('upload', upload)
    await trace.step('fill', fill)
    await trace.step('submit', submit)
  }
}
