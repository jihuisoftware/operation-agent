import { Button, host, useValue } from '@hermes/plugin-sdk'

import { $loginNavigation, $loginRequest, $loginWorkers, loginOwnerKey } from '../login-state'
import { fieldCount, fieldLimit } from '../web-automation/draft-length'
import { $workspaces, ownerKey } from '../workspace-state'

import type { Version, Website } from './types'

interface Props {
  website: Website
  platform: string
  version?: Version
  busy: boolean
  refresh: () => void
}

function AssistantLink({website, platform, busy}: Pick<Props,'website' | 'platform' | 'busy'>) {
  const owner = useValue(host.state.requestOwner)
  const current = useValue($workspaces)[ownerKey(owner)]
  const navigation = useValue($loginNavigation)
  const workers = useValue($loginWorkers)
  const {target} = website

  if (!target || !platform.startsWith('manual-')) {return null}

  const account = {...owner,account_id:target.account}
  const catalog = current?.catalog
  const business = catalog?.businesses.find(b => b.id === target.business_id)
  const page = catalog?.accounts.find(a => a.id === target.account)?.manual_platforms?.find(site => site.id === platform)
  const connected = workers[loginOwnerKey(account)]

  const ready = connected && !navigation && !busy && current?.selected?.topic_id === target.topic_id &&
    current.selected.business_id === target.business_id && catalog?.run_epoch === target.epoch &&
    catalog.current_business_id === target.business_id && business?.account === target.account && !business.archived &&
    !business.paused && page && !page.needs_home_confirmation && page.url.startsWith(website.origin + '/')

  return <Button disabled={!ready} onClick={() => {
    if (ready && page) {
      $loginRequest.set({ id:crypto.randomUUID(), owner:account, platform, url:page.url, openOnly:true, showAssistant:true })
    }
  }} size="sm" variant="outline">打开本站网页助手</Button>
}

export function WebsiteGoal({ website, version, busy, platform, refresh }: Props) {
  const { limits, verified } = website

  return <section aria-label="网站试写目标" className="tr-banner space-y-1 break-words text-sm">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <p>{website.origin} · {website.account_hint} · {website.purpose}</p>
      <AssistantLink busy={busy} platform={platform} website={website} />
      <Button disabled={busy} onClick={refresh} size="sm" variant="link">刷新网站状态</Button>
    </div>
    {verified ? <>
      <p>字段规则第 {website.version} 版 · {website.editor}</p>
      <p>
        <span>标题 {version ? fieldCount(version.title.length, limits.title) : fieldLimit(limits.title)}</span>
        {' · '}
        <span>正文 {version ? fieldCount(version.body.replaceAll('\r\n', '\n').length, limits.body) : fieldLimit(limits.body)}</span>
      </p>
      <p className="text-xs">上限来自两次一致的网页验证，仅供试写参考。部分表情占两位。以当前网页为准。</p>
    </> : <p>
      {website.blocked ? '字段规则已冻结，请重新示范。' : '字段已验证 ' + website.passes + '/2 次。'}
      在「运营画面 → 网页助手 → 学习草稿字段」核对编辑区，验证前按当前偏好试写。
    </p>}
    <p className="text-xs">训练不会向网页发送内容。网站账号或规则变化后，请刷新核对。</p>
  </section>
}
