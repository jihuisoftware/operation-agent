import type { PluginContext } from '@hermes/plugin-sdk'

import type { LoginOwner } from './login-state'
import { temporaryLink } from './shortcut-privacy'
import { type ManualPlatform, reloadWorkspaces, updateManualPlatforms } from './workspace-state'

const sites = [
  ['微博', 'weibo.com', '新浪微博', 'weibo'],
  ['快手', 'www.kuaishou.com', 'kuaishou'],
  ['今日头条', 'www.toutiao.com', '头条', 'toutiao'],
  ['百家号', 'baijiahao.baidu.com'],
  ['微信视频号', 'channels.weixin.qq.com', '视频号'],
  ['豆瓣', 'www.douban.com', 'douban'],
  ['简书', 'www.jianshu.com'],
  ['掘金', 'juejin.cn', '稀土掘金'],
  ['CSDN', 'www.csdn.net'],
  ['YouTube', 'www.youtube.com', '油管'],
  ['Instagram', 'www.instagram.com'],
  ['TikTok', 'www.tiktok.com'],
  ['Facebook', 'www.facebook.com'],
  ['X', 'x.com', 'Twitter', '推特'],
  ['LinkedIn', 'www.linkedin.com', '领英'],
  ['Reddit', 'www.reddit.com']
]

export function platformAddress(input: string) {
  const value = input.trim()

  if (!value || /[\s\\]/.test(value) || temporaryLink(value) || /^(?!https?:\/\/)[a-z][a-z\d+.-]*:\/\//i.test(value)) {
    return
  }

  try {
    const address = new URL(/^https?:\/\//i.test(value) ? value : 'https://' + value)

    if (
      address.username ||
      address.password ||
      !/^[a-z0-9.-]+\.[a-z0-9-]+$/.test(address.hostname) ||
      address.href.length > 2048
    ) {
      return
    }

    return address
  } catch {
    return
  }
}

// Keep the original origin in the partition key when promoting a saved Weibo shortcut.
export function weiboOrigin(page: ManualPlatform) {
  if (page.needs_home_confirmation) { return undefined }
  const origin = platformAddress(page.url)?.origin

  return origin === 'https://weibo.com' || origin === 'https://www.weibo.com' ? origin : undefined
}

export function resolvePlatform(input: string) {
  const value = input.trim()
  const address = platformAddress(value)

  if (address) {
    const host = address.hostname.replace(/^www\./, '')
    const site = sites.find(([, domain]) => domain.replace(/^www\./, '') === host)

    return { name: site?.[0] || host, url: address.href, byUrl: true }
  }

  const site = sites.find(([name, , ...aliases]) =>
    [name, ...aliases].some(alias => alias.toLowerCase() === value.toLowerCase())
  )

  const url = site ? 'https://' + site[1] + '/' : ''

  return { name: site?.[0] || value, url, byUrl: false }
}

export interface PlatformOwner extends LoginOwner {
  business_id: string
  account_id: string
}

export async function changePlatform(
  ctx: PluginContext,
  owner: PlatformOwner,
  change: { action: 'add_platform'; name: string; url: string } | { action: 'remove_platform'; id: string } |
    { action: 'use_platform_home'; id: string; url: string }
) {
  if (change.action === 'add_platform' && (temporaryLink(change.url) || temporaryLink(change.name))) {
    throw new Error('链接可能含有临时凭据，请改用网站首页。')
  }

  const { manual_platforms } = await ctx.rest<{ manual_platforms: ManualPlatform[] }>('/workspaces', {
    owner,
    method: 'POST',
    body: { ...change, business_id: owner.business_id, account_id: owner.account_id }
  })

  updateManualPlatforms(owner, owner.account_id, manual_platforms)
}

export async function checkPlatform(ctx: PluginContext, owner: PlatformOwner, name: string, url: string) {
  const catalog = await reloadWorkspaces(ctx, owner)

  if (!catalog) { throw new Error('暂时无法读取平台列表，请稍后再核对。') }
  const business = catalog.businesses.find(item => item.id === owner.business_id && !item.archived)
  const account = catalog.accounts.find(item => item.id === owner.account_id)

  if (!account || business?.account !== owner.account_id) {
    throw new Error('业务账号已变化，请返回运营平台核对。')
  }

  if (!account.manual_platforms?.some(page => !page.needs_home_confirmation && page.name === name && page.url === url)) {
    throw new Error('此账号未找到名称和网址都一致的平台，请检查平台列表后再决定是否添加。')
  }
}
