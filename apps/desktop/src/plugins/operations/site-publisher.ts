import type { BrowserExecution } from './browser-execution'
import { navigateGuest } from './browser-navigation'
import { waitForRead } from './browser-wait'
import { inspectLoginPage } from './login-page'
import { inspectSiteLogin } from './site-login'
import { type Edition, type PageResult, publicationPage, type PublicationStep } from './site-publisher-page'
import type { Api } from './types'
import { consumeWrite, prepareSiteMedia } from './write-session'

export async function publishSite(
  execution: BrowserExecution,
  api: Api,
  worker: string,
  sleep: (ms: number) => Promise<unknown>
) {
  const { command, guest } = execution
  const p = command.payload

  const edition: Edition = {
    origin: p.origin,
    account_id: p.account_id,
    platform: p.platform,
    title: p.title,
    body: p.body,
    video: p.video,
    media: p.media,
    formats: p.formats,
    url: p.url
  }

  const submitted = () => execution.dispatchState === 'submission_started'

  async function run(phase: PublicationStep['phase'], extra: Partial<PublicationStep> = {}) {
    execution.assert()

    if (new URL(guest.getURL()).origin !== edition.origin) {
      throw Error('请先切回原站点')
    }

    const step: PublicationStep = { edition, phase, until: command.expires * 1000, ...extra }
    const args = [JSON.stringify(step), inspectLoginPage.toString(), inspectSiteLogin.toString()]

    return execution.wait<PageResult>(
      () => guest.executeJavaScript('(' + publicationPage.toString() + ')(' + args.join(',') + ')'),
      15000,
      true,
      '核对分发页面'
    )
  }

  async function check() {
    const live = await api<{ ok: boolean }>('/worker/site-publication/check', { id: command.id, worker })
    execution.assert()

    if (live?.ok !== true) {
      throw Error('分发授权已失效')
    }
  }

  async function write() {
    if (!command.write_attempt) {
      throw Error('缺少写入许可')
    }

    let page = await run('locate')

    if (page.link) {
      if (new URL(page.link).origin !== edition.origin) {
        throw Error('创作入口跨站')
      }

      await navigateGuest(guest, page.link, sleep, execution)
      page = await run('locate')
    }

    const mark = page.mark

    if (!mark) {
      throw Error('没有找到原编辑器')
    }

    const media = await prepareSiteMedia(execution, api, worker)
    await run('fill', { mark, files: media.files, until: media.until })
    await waitForRead(
      () => run('validate', { mark }),
      item => item.ready === true,
      45000,
      false,
      sleep,
      execution,
      false
    )
    await execution.submission()
    const expires = await consumeWrite(execution, api, worker)

    if (!expires) {
      throw Error('未收到一次性发布许可')
    }

    await run('commit', { mark, until: expires * 1000 })
  }

  try {
    await check()

    if (!p.verify_only) {
      await write()
    } else if (edition.url) {
      await run('leave')

      if (new URL(edition.url).origin !== edition.origin) {
        throw Error('公开作品地址已变化')
      }

      await navigateGuest(guest, edition.url, sleep, execution, true)
    }

    const result = await waitForRead(
      async () => (guest.isLoadingMainFrame?.() ? ({} as PageResult) : run('read')),
      page => Boolean(page.post),
      12000,
      true,
      sleep,
      execution,
      false
    )

    if (p.verify_only) {
      await check()
    }

    if (result.post) {
      return { state: 'confirmed', post: result.post }
    }

    return { state: 'unknown', error: '没有核实唯一的公开作品，请只读核对' }
  } catch (error) {
    execution.assert()
    const message = error instanceof Error ? error.message : ''

    return {
      state: submitted() || p.verify_only ? 'unknown' : 'failed',
      submitted: submitted(),
      error: submitted() ? '已申请提交，请核对原作品，勿重发' : message.slice(0, 150) || '网页分发未完成，请核对编辑器'
    }
  }
}
