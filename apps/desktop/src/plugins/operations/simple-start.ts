import type { Policy } from './types'
import { applyMode, workMode } from './plan-config'

const industries = [
  ['咖啡', '咖啡店', '咖啡', '选豆'],
  ['烘焙', '烘焙店', '烘焙', '面包'],
  ['宠物', '宠物店', '养宠', '宠物'],
  ['摄影', '摄影工作室', '摄影', '拍摄'],
  ['餐饮', '餐饮店', '美食', '探店'],
  ['教育', '教育工作室', '学习方法', '教学'],
  ['美妆', '美妆分享', '美妆', '护肤']
]

/** Local editable suggestions only. No lookup, scraping, paid call or permission change. */
export function suggestBusiness(input: string) {
  const sentence = input.trim()
  const first = sentence.split(/[，,。；;！!？?\n]/)[0].trim()
  const industry = industries.find(([word]) => sentence.includes(word))
  const quoted = first.match(/[「“《]([^」”》]{1,30})[」”》]/u)?.[1]
  const description = first
    .replace(
      /^(?:我们|我)?(?:在.{1,12}?(?=经营|开了|开一家|做))?(?:经营着?|经营了|开了|开|做|是)?(?:一家|一个|一间)?/u,
      ''
    )
    .trim()
  const clean = (quoted || description).replace(/[\\/:*?"<>|]/g, ' ').trim()
  const name = /^https?:/i.test(first) ? '我的内容工作室' : clean.slice(0, 32) || industry?.[1] || '我的业务'
  const audience =
    sentence.match(/(?:吸引|写给|面向|服务于|主要服务|针对)([^，,。；;！!？?\n]{1,40})/u)?.[1]?.trim() ?? ''
  const keywords = [...new Set([...(industry?.slice(2) ?? []), name, audience].filter(Boolean))]
  return { name, audience, keywords }
}

export const modes = [
  { id: 'content', title: '内容助手', hint: '找资料、选题、做草稿。关闭发布和互动。' },
  { id: 'assisted', title: '半自动运营', hint: '收取评论和私信。发稿、回复评论和私信都由你确认。' },
  { id: 'automatic', title: '自主运营', hint: '按审核策略排期，可主动评论、使用已授权问答。私信仍逐条确认。' }
] as const
export type SimpleMode = (typeof modes)[number]['id']

export function modeFor(policy: Policy) {
  if (workMode(policy) === 'content' && !Object.values(policy.allowed).some(Boolean)) return 'content'
  const mode = policy.manual_confirmation ? 'assisted' : 'automatic'
  const preset = applyMode(policy, mode)
  const matches = (a: Record<string, boolean>, b: Record<string, boolean>) =>
    Object.keys(b).every(key => Boolean(a[key]) === b[key])
  if (
    matches(policy.modules, preset.modules) &&
    matches(policy.allowed, preset.allowed) &&
    policy.receive?.dm &&
    policy.receive.reply &&
    !policy.receive.follow &&
    policy.receive_reactions
  )
    return mode
  return 'custom'
}
