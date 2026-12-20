import { Button } from '@hermes/plugin-sdk'
import { useSearchParams } from 'react-router'

export interface LayoutReview {
  transferred?: boolean
  action_id: string | null
  day: string | null
  pending: boolean
}

const destinations = {
  publish: { name: '图文发布', button: '查看原发布记录', tab: 'published' },
  comment: { name: '主动评论', button: '查看原评论记录', tab: 'comment' }
}

interface LinkProps {
  kind: keyof typeof destinations
  id?: string
}

export function ReviewLink({ kind, id }: LinkProps) {
  const [, setParams] = useSearchParams()
  const { button, tab } = destinations[kind]

  function open() {
    setParams(previous => {
      const next = new URLSearchParams(previous)

      for (const field of ['record', 'selected', 'action', 'status', 'before', 'focus', 'page', 'source', 'state']) {
        next.delete(field)
      }

      next.set('tab', tab)

      if (id) {next.set('record', id)}

      return next
    })
  }

  return <Button onClick={open} size="sm" variant={id ? 'outline' : 'ghost'}>{id ? button : '返回主动评论列表'}</Button>
}

interface Props {
  kind: keyof typeof destinations
  review?: LayoutReview | null
  opened?: string | null
  localRecord?: string
  expand?: (id: string) => void
}

export function LayoutNotice({ kind, review, opened, localRecord, expand }: Props) {
  if (!review) {return null}
  const { name, button } = destinations[kind]
  const id = review.action_id

  if (id && opened === id) {return null}

  return (
    <section aria-label={name + '暂停提醒'} className="flex flex-wrap items-center justify-between gap-3 border-b pb-3 text-sm">
      <div>
        <p className="font-medium">{name}已暂停</p>
        <p className="text-muted-foreground">
          {review.transferred ? '请在「业务与主题 → 查看迁移记录」核对原设备的结果和当前页面。'
            : id ? <>{review.day} · {review.pending ? '结果待核对' : '页面待核对'}。请在原记录中确认后再恢复。</>
            : '找不到原动作记录，请保持暂停并检查当前主题。'}
        </p>
      </div>
      {id && (id === localRecord && expand ?
        <Button onClick={() => expand(id)} size="sm" variant="outline">{button}</Button>
        : <ReviewLink id={id} kind={kind} />)}
    </section>
  )
}
