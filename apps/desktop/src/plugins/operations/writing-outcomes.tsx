import { Badge, Button } from '@hermes/plugin-sdk'

interface Work {
  kind?: 'edit'
  before?: number
  after?: number
  key: string
  title: string
  scene: string
  included: boolean
  adopted: boolean
  verified: boolean
  direction: string
  parts: string[]
}

export interface OutcomeReport {
  edits_only?: boolean
  items: Work[]
  declined: number
  stamp: string
}

interface Props {
  report: OutcomeReport
  disabled: boolean
  select: (sample: string, included: boolean) => void
}

function description(work: Work) {
  if (!work.parts.length) { return '标题、配文与图片均未改动' }

  if (work.parts.length === 1) { return '只改' + work.parts[0] }

  return '改了' + work.parts.join('、')
}

export function WritingOutcomes({ report, disabled, select }: Props) {
  const { items, declined } = report
  const included = items.filter(item => item.included)

  if (!items.length && !declined) { return null }

  return <details className="space-y-3 text-sm">
    <summary className="cursor-pointer font-medium">{report.edits_only ? '改稿记录' : '改稿与采用记录'} · {included.length} 篇可参考</summary>
    <p className="text-xs leading-5 text-muted-foreground">
      同一作品只比较成稿和当前版本，改回原文后不再统计这次修改。普通稿件只参考文字改动，不能据此推断审核、发布或效果。
    </p>
    {declined > 0 && <p className="text-xs">暂不发 {declined} 篇，不参与改稿建议，也不推测原因。</p>}
    <p className="text-xs text-muted-foreground">
      暂停参考只影响本篇的改稿统计与偏好推荐。已保存的偏好、文章评分和选题反馈保持原样。
    </p>
    <ul aria-label="创作依据" className="max-h-80 divide-y overflow-y-auto">
      {items.map(item => <li className="space-y-2 py-3" key={item.key}>
        <p className="break-words font-medium">{item.title}</p>
        <div className="flex flex-wrap gap-1">
          <Badge>{item.scene}</Badge>
          <Badge variant="muted">{description(item)}</Badge>
          {item.adopted && <Badge variant="success">人工审核采用</Badge>}
          {item.verified && <Badge variant="success">已核实发布</Badge>}
          {item.kind === 'edit' ? (
            <Badge variant="muted">正文 {item.before} → {item.after} 字</Badge>
          ) : !item.verified && !item.adopted && <Badge variant="muted">尚未采用</Badge>}
          {!item.included && <Badge variant="muted">已暂停</Badge>}
        </div>
        {item.direction && <p className="text-xs">本人选题反馈 · {item.direction}</p>}
        <Button aria-label={(item.included ? '暂停参考' : '恢复参考') + ' · ' + item.title} disabled={disabled}
          onClick={() => select(item.key, !item.included)} size="sm" variant="outline">
          {item.included ? '暂停参考' : '恢复参考'}
        </Button>
      </li>)}
    </ul>
  </details>
}
