import { type BrowserExecution } from './browser-execution'
import { READINESS_MS } from './browser-timeouts'
import type { BrowserTrace } from './browser-trace'
import { BrowserReadinessError, waitForRead } from './browser-wait'
import { computerPublish, type PublishAction } from './computer-publish'
import type { Api, BrowserCommand, Policy } from './types'

export class UploadNotReadyError extends Error {}

interface PublishIO {
  execution: BrowserExecution
  api: Api
  navigate: (url: string) => Promise<void>
  clickLabel: (label: string) => Promise<void>
  page: (operation: string, data: Record<string, unknown>) => Promise<any>
  ready: (phase: string, data?: Record<string, any>) => Promise<unknown>
  trace: BrowserTrace
  worker?: string
  sleep?: (ms: number) => Promise<unknown>
}

export async function publishPost(command: BrowserCommand, method: Policy['publish_method'], io: PublishIO) {
  const { execution, api, navigate, clickLabel, page, ready, trace, worker, sleep } = io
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
      try { await ready('publish', content) }
      catch (error) {
        if (error instanceof BrowserReadinessError && attempt > 0) throw new UploadNotReadyError('图片仍在处理，本次未点击发布')
        throw error
      }
      const result = await page('commit-post', {...content, report_upload_pending:true})
      if (result.state !== 'upload_pending' || result.submitted !== false) return result
      await (sleep || (ms => new Promise(resolve => setTimeout(resolve, ms))))(500)
    }
    throw new UploadNotReadyError('图片仍在处理，本次未点击发布')
  }

  if (method === 'computer_use') {
    await navigate('https://www.xiaohongshu.com/explore')
    await computerPublish({
      observe: () => waitForRead<PublishAction[]>(() => page('publish-controls', { title: content.title }),
        controls => controls.length > 0, READINESS_MS, false, sleep, execution),
      choose: (controls, turn) => api('/worker/publish-decision', { command_id: command.id, worker, controls, turn }),
      actions: {
        // The home-page plus normally opens a popup. Follow its official destination in this account's guest.
        entry: () => navigate(editor),
        tab: async () => { await clickLabel('上传图文'); await ready('upload') },
        upload, fill, submit
      },
      trace
    })
  } else {
    await trace.step('open_editor', async () => {
      await navigate(editor)
      await clickLabel('上传图文')
      await ready('upload')
    })
    await trace.step('upload', upload)
    await trace.step('fill', fill)
    await trace.step('submit', submit)
  }
}
