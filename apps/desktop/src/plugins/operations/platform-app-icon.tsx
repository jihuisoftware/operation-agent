import { Codicon, Favicon } from '@hermes/plugin-sdk'
import {
  SiBilibili, SiCsdn, SiDouban, SiFacebook, SiGithub, SiInstagram, SiJuejin, SiKuaishou,
  SiMedium, SiPinterest, SiReddit, SiSinaweibo, SiTiktok, SiWechat, SiX, SiXiaohongshu, SiYoutube, SiZhihu
} from '@icons-pack/react-simple-icons'

import { platformAddress } from './manual-platforms'

interface AppIcon {
  Icon: typeof SiZhihu
  tile: string
  glyph: string
}

const platformIcons: Partial<Record<string, AppIcon>> = {
  xiaohongshu: { Icon: SiXiaohongshu, tile: 'bg-[#ff2442]', glyph: 'size-10/12 text-white' },
  zhihu: { Icon: SiZhihu, tile: 'bg-white', glyph: 'size-full text-[#0084ff]' },
  weibo: { Icon: SiSinaweibo, tile: 'bg-white', glyph: 'size-full text-[#e6162d]' },
  bilibili: { Icon: SiBilibili, tile: 'bg-[#fb7299]', glyph: 'size-9/12 text-white' },
  wechat: { Icon: SiWechat, tile: 'bg-[#07c160]', glyph: 'size-9/12 text-white' },
  douyin: { Icon: SiTiktok, tile: 'bg-[#161823]', glyph: 'size-8/12 text-white drop-shadow-[-1px_-1px_0_#25f4ee] drop-shadow-[1px_1px_0_#fe2c55]' }
}

const siteIcons: Record<string, AppIcon['Icon']> = {
  'bilibili.com': SiBilibili,
  'csdn.net': SiCsdn,
  'douban.com': SiDouban,
  'douyin.com': SiTiktok,
  'facebook.com': SiFacebook,
  'github.com': SiGithub,
  'instagram.com': SiInstagram,
  'juejin.cn': SiJuejin,
  'kuaishou.com': SiKuaishou,
  'medium.com': SiMedium,
  'pinterest.com': SiPinterest,
  'reddit.com': SiReddit,
  'tiktok.com': SiTiktok,
  'twitter.com': SiX,
  'weibo.com': SiSinaweibo,
  'x.com': SiX,
  'xiaohongshu.com': SiXiaohongshu,
  'youtu.be': SiYoutube,
  'youtube.com': SiYoutube,
  'zhihu.com': SiZhihu
}

interface PlatformAppIconProps {
  platform: string
  compact?: boolean
  url?: string
}

export function PlatformAppIcon({ platform, compact = false, url }: PlatformAppIconProps) {
  const icon = Object.hasOwn(platformIcons, platform) ? platformIcons[platform] : undefined
  const size = compact ? 'size-5 rounded-[5px]' : 'size-7 rounded-[7px]'
  const tile = `inline-flex shrink-0 items-center justify-center overflow-hidden ${size}`

  if (icon) {
    return (
      <span aria-hidden="true" className={`${tile} ${icon.tile}`}>
        <icon.Icon className={icon.glyph} />
      </span>
    )
  }

  if (!url) { return null }

  const site = platformAddress(url)
  const domain = Object.keys(siteIcons).find(host => site?.hostname === host || site?.hostname.endsWith('.' + host))
  const Brand = domain && siteIcons[domain]

  if (Brand) {
    return (
      <span aria-hidden="true" className={`${tile} bg-white`}>
        <Brand className="size-9/12" color="default" />
      </span>
    )
  }

  // The saved address can contain a private path or query. Only resolve the site root.
  return (
    <span aria-hidden="true" className={`${tile} bg-muted`}>
      <Favicon fallback={<Codicon name="globe" />} key={site?.origin} url={site?.origin} />
    </span>
  )
}
