import type { LessonPage } from './search-lesson-reader'
import { readSiteLogin } from './site-login'
import { digest } from './web-automation/surface'

const messages = {
  matched: '公开页的标题、正文、署名均一致，标注的发布时间不早于填写。',
  different: '文字相同，但公开署名与填写账号不一致。',
  changed: '原公开地址的标题或正文已变化，请回到原文核对。',
  earlier: '文字和署名相同，但页面标注的发布时间早于填写。',
  unknown: '文字相同，无法核实公开署名或发布时间。',
  multiple: '多个公开地址与同一份稿件相符，请手动核对是否重复。'
}

export interface DraftObservation {
  state: keyof typeof messages
  observed_at: string
}

export function observationMessage(state: DraftObservation['state']) {
  return Object.hasOwn(messages, state) ? messages[state] : undefined
}

export function observationText(check: DraftObservation) {
  const label = observationMessage(check.state) ?? '核对结果未知。'

  return label + '仅作网页核对，未登记发布，请勿重复提交。'
}

export async function draftPrincipal(page: LessonPage) {
  page.assertCurrent()

  if (!page.site.startsWith('manual-')) {
    throw Error('仅限手动添加的站点')
  }

  const observation = await readSiteLogin(page.guest, page.site, page.origin)
  const id = observation.account_id

  if (
    observation.state !== 'logged_in' ||
    typeof id !== 'string' ||
    !/^[\w.-]{1,100}$/.test(id) ||
    id.startsWith('web-')
  ) {
    throw Error('请先在当前窗口检查登录并核对账号')
  }

  return digest(id)
}
