import { Checkbox } from '@hermes/plugin-sdk'

import { LOGIN_PAGES } from './platform-directory'
import type { Policy } from './types'

export interface InboxOption {
  name: string
  site: string
  identity: string
  origin: string
  binding: string
}

interface Props {
  policy: Policy
  options?: InboxOption[]
  change: (policy: Policy) => void
}

export function inboxName(site: string) {
  return LOGIN_PAGES.find(page => page.id === site)?.name ?? '自定义网站 ' + site.slice(-6)
}

export function ScheduledInboxes({ policy, options, change }: Props) {
  const selected = policy.scheduled_inboxes ?? {}
  const sites = new Set([...Object.keys(selected), ...(options ?? []).map(row => row.site)])

  if (!options || (!policy.modules.dm && !Object.keys(selected).length)) {
    return null
  }

  function toggle(site: string, token?: string) {
    const next = { ...selected }

    if (token) {
      next[site] = token
    } else {
      delete next[site]
    }

    const updated = { ...policy, scheduled_inboxes: next }

    if (!token && policy.inbox_drafts) {
      updated.inbox_drafts = policy.inbox_drafts.filter(key => key !== site)
    }

    change(updated)
  }

  return (
    <fieldset className="min-w-0 space-y-2">
      <legend>其他平台定时收件</legend>
      <p className="text-xs text-muted-foreground">
        先在「消息处理」勾选已登录平台，再在这里授权。保存后按收件间隔读取已开启的通知栏目，打开通知可能标为已读。不会发消息、回关或读取私信。
      </p>
      {!policy.modules.dm && <p>「收到通知处理」已关闭，定时收件暂停。</p>}
      {Array.from(sites, site => {
        const row = options.find(item => item.site === site)
        const checked = Boolean(selected[site])
        const stale = checked && selected[site] !== row?.binding
        const disabled = site === 'weibo' && !policy.notification_platforms?.includes(site)

        return (
          <div className="space-y-1" key={site}>
            <label className="flex cursor-pointer items-start gap-2 break-all">
              <Checkbox
                checked={checked}
                disabled={!checked && (disabled || !policy.modules.dm)}
                onCheckedChange={value => toggle(site, value === true ? row?.binding : undefined)}
              />
              <span>
                {row?.name ?? inboxName(site)}
                {stale ? ' · 原账号不可用，请取消后重新核对' : row && ' · ' + row.identity}
                {disabled && ' · 需先开启微博通知'}
                {site === 'bilibili' && ' · 不含新增关注'}
              </span>
            </label>
            {checked && (
              <DraftConsent
                change={change}
                disabled={stale || disabled}
                name={row?.name ?? inboxName(site)}
                policy={policy}
                site={site}
              />
            )}
          </div>
        )
      })}
      {Object.keys(selected).length > 0 && (
        <p className="text-xs text-muted-foreground">
          自动拟稿会将新收到的评论文字交给当前文本模型，可能产生费用。每轮最多拟 3
          条，其他评论留待人工处理。草稿需复核后自行发送。
        </p>
      )}
      {!sites.size && <p className="text-xs text-muted-foreground">暂无已勾选且能核实账号的平台。</p>}
    </fieldset>
  )
}

interface ConsentProps extends Props {
  site: string
  name: string
  disabled: boolean
}

function DraftConsent({ site, name, disabled, policy, change }: ConsentProps) {
  const selected = policy.inbox_drafts ?? []
  const checked = selected.includes(site)
  const canReceive = policy.modules.dm && (policy.receive?.reply ?? policy.allowed.reply)

  return (
    <label className="ml-6 flex cursor-pointer items-center gap-2 text-sm">
      <Checkbox
        aria-label={name + '自动拟回复草稿'}
        checked={checked}
        disabled={!checked && (disabled || !canReceive)}
        onCheckedChange={value =>
          change({
            ...policy,
            inbox_drafts: value === true ? [...selected, site] : selected.filter(key => key !== site)
          })
        }
      />
      自动拟回复草稿{!canReceive && ' · 需开启接收评论'}
    </label>
  )
}
