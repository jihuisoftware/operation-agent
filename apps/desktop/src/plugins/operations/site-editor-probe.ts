import type { BrowserExecution } from './browser-execution'
import { inspectLoginPage } from './login-page'
import { inspectSiteLogin } from './site-login'
import { type PageResult, publicationPage, type PublicationStep } from './site-publisher-page'

function reason(error: unknown) {
  const text = String(error)

  if (/登录|账号|敏感页面/.test(text)) {return 'login'}

  if (/已有|未完成的输入/.test(text)) {return 'occupied'}

  if (/长度上限/.test(text)) {return 'length'}

  if (/上传/.test(text)) {return 'upload'}

  return 'unsupported'
}

/** Reuse the actual empty-page preflight. Only lengths and media type/count cross into the guest. */
export async function inspectEditor(execution: BrowserExecution) {
  const { command, guest } = execution
  const { origin, platform, account_id, shape } = command.payload
  const url = guest.getURL()

  if (new URL(url).origin !== origin || !Number.isSafeInteger(shape?.media) || shape.media < 0 || shape.media > 18) {
    return { state: 'failed', editor: 'expired' }
  }

  const step: PublicationStep = {
    phase: 'locate',
    until: command.expires * 1000,
    lengths: { title: shape.title, body: shape.body },
    edition: {
      origin,
      platform,
      account_id,
      title: '',
      body: '',
      media: Array(shape.media).fill(''),
      formats: shape.formats,
      video: shape.video ? 'mp4' : ''
    }
  }

  const args = [JSON.stringify(step), inspectLoginPage.toString(), inspectSiteLogin.toString()]

  try {
    const result = await execution.wait<PageResult>(
      () => guest.executeJavaScript('(' + publicationPage.toString() + ')(' + args.join(',') + ')'),
      10000,
      true,
      '只读检查发布页面'
    )

    if (guest.getURL() !== url || guest.isLoadingMainFrame?.()) {return { state: 'failed', editor: 'expired' }}
    const editor = result.mark ? 'ready' : result.link ? 'entry' : 'unsupported'

    return { state: 'confirmed', editor }
  } catch (error) {
    execution.assert()

    return { state: 'confirmed', editor: reason(error) }
  }
}
