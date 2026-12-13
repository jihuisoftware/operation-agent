import { type CronBlueprintOwner, type PluginContext, useValue, host } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import type { AssistantProfile } from './business-chat'
import { $workspaces, ownerKey } from './workspace-state'
import atlas from './assistant-portraits.jpg'
import './assistant-avatar.css'

export const presets = [
  '小夏',
  '林川',
  '安安',
  '阿野',
  '知秋',
  '明远',
  '阿泽',
  '小舒',
  '周牧',
  '米粒',
  '安迪',
  '若兰',
  '亦文',
  '安禾',
  '小树',
  '嘉宁',
  '时雨',
  '露娜',
  '清岚',
  '里奥',
  '知微',
  '青松',
  '小满',
  '星野'
].map((name, i) => ({
  name,
  portrait: 'p' + String(i + 1).padStart(2, '0'),
  style: [
    '温暖自然，善于捕捉日常细节',
    '条理清晰，重视事实与可操作性',
    '细腻耐心，关注读者的感受',
    '好奇健谈，善用具体的故事',
    '简明克制，重视设计与留白',
    '沉稳亲切，深入浅出地解释问题'
  ][i % 6]
}))
export function recommendations(name: string, round: number) {
  const seed = Array.from(name).reduce((sum, c) => sum + c.codePointAt(0)!, 0)
  const start = /咖啡|茶室|烘焙/.test(name) ? 0 : /宠物|猫|狗/.test(name) ? 9 : /科技|软件/.test(name) ? 1 : seed % 24
  return [0, 1, 2].map(i => presets[(start + round * 3 + i) % presets.length])
}
const pending = new Map<string, Promise<string>>()
const pictures = new Map<string, string>()
function thumbnail(
  ctx: PluginContext,
  owner: CronBlueprintOwner,
  business: string,
  portrait: string,
  size: number,
  key: string
) {
  const loading = pending.get(key)
  if (loading) return loading
  const request = ctx
    .rest<{ data: string }>('/assistant/portrait?' + new URLSearchParams({ business, portrait, size: String(size) }), {
      owner
    })
    .then(r => {
      const url = 'data:image/webp;base64,' + r.data
      pictures.set(key, url)
      if (pictures.size > 96) pictures.delete(pictures.keys().next().value!)
      return url
    })
    .finally(() => pending.delete(key))
  pending.set(key, request)
  return request
}

interface Props {
  business: string
  profile?: AssistantProfile
  ctx?: PluginContext
  owner?: CronBlueprintOwner
  size: number
  kind?: 'current' | 'past' | 'heading' | 'reply' | 'profile' | 'byline' | 'welcome' | 'choice' | 'gallery' | 'notice'
  preview?: string
}
export function AssistantAvatar({ ctx, owner, business, profile, size, kind, preview }: Props) {
  const portrait = profile?.portrait || ''
  const custom = /^[a-f0-9]{64}$/.test(portrait)
  const resolution = [64, 128, 256, 512].find(n => n >= size * (window.devicePixelRatio || 1)) ?? 512
  const key =
    owner && custom ? JSON.stringify([ownerKey(owner), business, portrait, profile?.revision, resolution]) : ''
  const [loaded, setLoaded] = useState<{ key: string; url: string }>()
  const [broken, setBroken] = useState('')
  useEffect(() => {
    if (!ctx || !owner || !key || preview || pictures.has(key)) return
    let active = true
    void thumbnail(ctx, owner, business, portrait, resolution, key)
      .then(url => {
        if (active) setLoaded({ key, url })
      })
      .catch(() => {
        if (active) setBroken(key)
      })
    return () => {
      active = false
    }
  }, [ctx, owner, key, business, portrait, resolution, preview])
  const index = portrait
    ? presets.findIndex(r => r.portrait === portrait)
    : profile?.avatar
      ? -1
      : parseInt(business.slice(0, 6), 16) % presets.length
  const url = preview || (key && (loaded?.key === key ? loaded.url : pictures.get(key)))
  const fallback = profile?.avatar || Array.from(profile?.name || '助')[0]
  const number = Number.isNaN(index) ? 0 : index
  return (
    <span
      aria-hidden="true"
      className="assistant-portrait"
      data-kind={kind}
      style={{ '--portrait-diameter': size / 16 + 'rem' } as React.CSSProperties}
    >
      {url && broken !== url ? (
        <img src={url} alt="" onError={() => setBroken(url)} />
      ) : number >= 0 && broken !== atlas ? (
        <img
          src={atlas}
          className="assistant-atlas"
          alt=""
          style={{ left: -(number % 6) * 100 + '%', top: -Math.floor(number / 6) * 100 + '%' }}
          onError={() => setBroken(atlas)}
        />
      ) : (
        <span>{fallback}</span>
      )}
    </span>
  )
}

export function BusinessByline({ ctx, businessId }: { ctx: PluginContext; businessId?: string }) {
  const owner = useValue(host.state.requestOwner)
  const state = useValue($workspaces)[ownerKey(owner)]
  const business = state?.catalog?.businesses.find(b => b.id === (businessId ?? state.selected?.business_id))
  return business ? (
    <span className="inline-flex items-center gap-2 text-sm text-muted-foreground">
      <AssistantAvatar
        ctx={ctx}
        owner={owner}
        business={business.id}
        profile={business.assistant}
        size={24}
        kind="byline"
      />
      {business.assistant?.name || '业务助手'}
    </span>
  ) : null
}
