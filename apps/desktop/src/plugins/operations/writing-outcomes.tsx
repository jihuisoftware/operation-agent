import { Badge, Button, Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@hermes/plugin-sdk'

const choices = { all: '全部参考', title: '只参考标题', body: '只参考正文', none: '暂停整篇' }

type Part = 'title' | 'body'
type Sampling = Partial<Record<Part, 'counted' | 'duplicate' | 'older'>>

interface Work {
  kind?: 'edit'
  focus?: keyof typeof choices
  changes?: string[]
  sampling?: Sampling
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
  focus?: (sample: string, value: string) => void
}

function description(work: Work) {
  if (!work.parts.length) { return '标题、配文与图片均未改动' }

  if (work.parts.length === 1) { return '只改' + work.parts[0] }

  return '改了' + work.parts.join('、')
}

function Reference({ item, disabled, select, focus }: Omit<Props, 'report'> & { item: Work }) {
  const partial = item.focus === 'title' || item.focus === 'body'

  if (item.kind !== 'edit' || !item.focus || !focus || (!partial && item.parts.length < 2)) {
    return <Button aria-label={(item.included ? '暂停参考' : '恢复参考') + ' · ' + item.title} disabled={disabled}
      onClick={() => select(item.key, !item.included)} size="sm" variant="outline">
      {item.included ? '暂停参考' : '恢复参考'}
    </Button>
  }

  return <div className="space-y-1.5">
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-xs">改稿参考范围</span>
      <div className="w-36">
        <Select disabled={disabled} onValueChange={value => focus(item.key, value)} value={item.focus}>
          <SelectTrigger aria-label={'改稿参考范围 · ' + item.title}><SelectValue /></SelectTrigger>
          <SelectContent>
            {Object.entries(choices).map(([value, label]) => (
              <SelectItem disabled={item.parts.length < 2 && (value === 'title' || value === 'body')}
                key={value} value={value}>{label}</SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
    </div>
    {partial && <p className="text-xs text-muted-foreground">{item.focus === 'title' ? '正文' : '标题'}改动不参与改稿统计和偏好推荐。
      {!item.included && '选中的部分已还原，当前没有可参考的改动。'}</p>}
  </div>
}

function SamplingSummary({ items }: Pick<OutcomeReport, 'items'>) {
  if (!items.some(item => item.sampling)) {return null}

  const count = (part: Part) => items.filter(item => item.sampling?.[part] === 'counted').length

  return <div className="space-y-1 text-xs leading-5">
    <p className="font-medium">普通改稿统计 · 标题 {count('title')} 篇 · 正文 {count('body')} 篇</p>
    <p className="text-muted-foreground">每项取最近 8 篇符合条件的稿件。同场景里，改前和改后的标题、正文都相同时，每项只计一次。每份记录可单独暂停。</p>
  </div>
}

const samplingLabels = { counted: '已计入', duplicate: '改动重复，未另计', older: '不在最近 8 篇内' }

function SampleStatus({ sampling }: Pick<Work, 'sampling'>) {
  if (!sampling) {return null}

  const parts = [
    sampling.title && '标题' + samplingLabels[sampling.title],
    sampling.body && '正文' + samplingLabels[sampling.body]
  ].filter(Boolean)

  return parts.length ? <p className="text-xs text-muted-foreground">{parts.join(' · ')}</p> : null
}

export function WritingOutcomes({ report, disabled, select, focus }: Props) {
  const { items, declined } = report
  const included = items.filter(item => item.included)

  if (!items.length && !declined) { return null }

  return <details className="space-y-3 text-sm">
    <summary className="cursor-pointer font-medium">{report.edits_only ? '改稿记录' : '改稿与采用记录'} · {included.length} {items.some(item => item.sampling) ? '份允许参考' : '篇可参考'}</summary>
    <SamplingSummary items={items} />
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
            item.parts.includes('正文') && <Badge variant="muted">正文 {item.before} → {item.after} 字</Badge>
          ) : !item.verified && !item.adopted && <Badge variant="muted">尚未采用</Badge>}
          {!item.included && <Badge variant="muted">已暂停</Badge>}
        </div>
        <SampleStatus sampling={item.sampling} />
        {!!item.changes?.length && <p className="text-xs">可参考的变化 · {item.changes.join('、')}</p>}
        {item.direction && <p className="text-xs">本人选题反馈 · {item.direction}</p>}
        <Reference disabled={disabled} focus={focus} item={item} select={select} />
      </li>)}
    </ul>
  </details>
}
