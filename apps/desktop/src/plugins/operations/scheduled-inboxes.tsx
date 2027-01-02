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

export const identityHints = {
  unknown: '登录身份未确认，请在运营平台重新检查登录',
  verification: '请在运营平台完成安全验证，再检查登录',
  logged_out: '账号已退出，请重新登录原账号',
  unstable: '只能识别昵称或临时标识，需核实稳定的站内账号'
}

export interface InboxIssue {
  name: string
  reason: keyof typeof identityHints
}

interface Props {
  policy: Policy
  options?: InboxOption[]
  issues?: Record<string, InboxIssue>
  change: (policy: Policy) => void
}

export function inboxName(site: string) {
  return LOGIN_PAGES.find(page => page.id === site)?.name ?? '自定义网站 ' + site.slice(-6)
}

function identityLabel(row: InboxOption | undefined, issue: InboxIssue | undefined, stale: boolean) {
  if (issue) {
    const status = stale ? '定时收件已暂停' : '暂不能开启定时收件'

    return ' · ' + status + ' · ' + identityHints[issue.reason]
  }

  if (stale) {return ' · 原账号不可用，请取消后重新核对'}

  return row ? ' · ' + row.identity : ''
}

export function ScheduledInboxes({ policy, options, issues = {}, change }: Props) {
  const selected = policy.scheduled_inboxes ?? {}
  const sites = new Set([...Object.keys(selected), ...(options ?? []).map(row => row.site), ...Object.keys(issues)])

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
        const issue = issues[site]
        const name = row?.name ?? issue?.name ?? inboxName(site)
        const checked = Boolean(selected[site])
        const stale = checked && selected[site] !== row?.binding
        const needsWeibo = site === 'weibo' && !policy.notification_platforms?.includes(site)
        const disabled = needsWeibo || !!issue

        return (
          <div className="space-y-1" key={site}>
            <label className="flex cursor-pointer items-start gap-2 break-all">
              <Checkbox
                checked={checked}
                disabled={!checked && (disabled || !policy.modules.dm)}
                onCheckedChange={value => toggle(site, value === true ? row?.binding : undefined)}
              />
              <span>
                {name}
                {identityLabel(row, issue, stale)}
                {needsWeibo && ' · 需先开启微博通知'}
                {site === 'bilibili' && ' · 不含新增关注'}
              </span>
            </label>
            {checked && (
              <DraftConsent
                change={change}
                disabled={stale || disabled}
                name={name}
                policy={policy}
                site={site}
              />
            )}
          </div>
        )
      })}
      {Object.keys(selected).length > 0 && (
        <p className="text-xs text-muted-foreground">
          自动拟稿会将新收到的评论文字交给当前文本模型，可能产生费用。每轮最多尝试 3
          条，优先选择近期没有轮到的站点。其余评论留待人工处理，后续不会自动补拟。草稿需要单独复核。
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
      {disabled && checked && ' · 已暂停拟稿'}
    </label>
  )
}
