import { Button, ConfirmDialog } from '@hermes/plugin-sdk'
import { useState } from 'react'

const progress: Record<string, string> = { review_queued: '网页执行中', review_verify: '网页待核对', manual: '待接手', working: '处理中', site_checking: '回复待核对', handled: '已处理' }

export function siteComments(platform: string | undefined, kind: string) {
  return kind === 'reply' && /^(?:manual-[a-f0-9]{32}|weibo|douyin|bilibili|wechat)$/.test(platform || '')
}

export function siteProgress(value: string | null) {
  return value && Object.hasOwn(progress, value) ? value : ''
}

export function commentStatus(state: string) {
  return progress[siteProgress(state)] || '仅接收'
}

interface Filters {
  state: string
  disabled: boolean
  select: (state: string) => void
}

export function CommentFilters({ state, disabled, select }: Filters) {
  return (
    <nav aria-label="本站评论进度" className="flex flex-wrap gap-2">
      {[['', '全部'], ...Object.entries(progress)].map(([key, label]) => (
        <Button
          aria-pressed={state === key}
          disabled={disabled}
          key={key}
          onClick={() => select(key)}
          size="sm"
          variant={state === key ? 'secondary' : 'ghost'}
        >
          {label}
        </Button>
      ))}
    </nav>
  )
}

interface Props {
  state: string
  text: string
  busy: boolean
  change: (operation: 'take' | 'handle') => Promise<void>
}

export function SiteCommentActions({ state, text, busy, change }: Props) {
  const [confirm, setConfirm] = useState(false)

  if (state === 'handled') {
    return <p className="text-sm text-muted-foreground">已在本地办结，未通过应用发送回复。</p>
  }

  if (state !== 'manual' && state !== 'working') {
    return null
  }

  return (
    <section aria-label="本地处理进度" className="flex flex-wrap items-center gap-2">
      <p className="text-sm text-muted-foreground">仅记录本地进度。需要回复时，请在网站上自行处理。</p>
      {state === 'manual' ? (
        <Button disabled={busy} onClick={() => void change('take')} size="sm" variant="outline">
          接手这条评论
        </Button>
      ) : (
        <Button disabled={busy} onClick={() => setConfirm(true)} size="sm" variant="outline">
          标记本地已处理
        </Button>
      )}
      {confirm && (
        <ConfirmDialog
          cancelLabel="取消"
          confirmLabel="确认办结"
          description="办结后会保留处理记录，不会向网站发送内容。当前无法撤销办结。"
          dismissOnConfirm
          onClose={() => setConfirm(false)}
          onConfirm={() => change('handle')}
          open
          title="办结这条评论？"
        >
          <p className="max-h-48 overflow-auto break-words whitespace-pre-wrap">{text}</p>
        </ConfirmDialog>
      )}
    </section>
  )
}
