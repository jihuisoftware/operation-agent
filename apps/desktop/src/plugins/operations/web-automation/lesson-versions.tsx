import { Button, formatTimestamp } from '@hermes/plugin-sdk'

const fields = {
  route: '页面路径',
  title: '标题框',
  body: '正文框',
  labels: '字段标签',
  order: '填写顺序',
  list: '列表结构',
  marker: '评论标识',
  text: '评论正文位置'
}

export interface LayoutVersion {
  version: number
  verified_at: string | null
  changes: (keyof typeof fields)[]
  restore: string
}

export interface Suspension {
  reason: 'manual' | 'layout'
  changes: LayoutVersion['changes']
}

function validChanges(changes: LayoutVersion['changes'], draft: boolean) {
  const allowed = draft ? ['route', 'title', 'body', 'labels', 'order'] : ['route', 'list', 'marker', 'text']

  return Array.isArray(changes) && changes.length > 0 && changes.every(tag => allowed.includes(tag))
}

interface SuspensionProps {
  state?: { blocked?: boolean; suspension?: Suspension } | null
  draft?: boolean
}

function changedFields(changes: LayoutVersion['changes'], draft: boolean) {
  const route = draft ? '页面路径或新建用途' : '页面路径或栏目识别方式'

  return changes.map(tag => tag === 'route' ? route : fields[tag]).join('、')
}

export function PendingListChanges({ changes }: { changes?: LayoutVersion['changes'] }) {
  if (!changes || !validChanges(changes, false)) {return null}

  return <p className="text-sm" role="status">本页变化 · {changedFields(changes, false)}。请先核对栏目。确认后原规则将冻结，不能继续接收评论。</p>
}

export function LessonSuspension({ state, draft = false }: SuspensionProps) {
  if (!state?.blocked) {return null}

  const info = state.suspension
  const page = draft ? '空白新建页' : '对应的评论栏目'
  let cause = '未记录停用原因。'

  if (info?.reason === 'manual') {
    cause = '已手动停用这条规则。'
  } else if (info?.reason === 'layout' && validChanges(info.changes, draft)) {
    cause = '上次确认的变化 · ' + changedFields(info.changes, draft) + '。'
  }

  return <p className="text-xs leading-5 text-muted-foreground">{cause}请在{page}重新示范，再分别打开两个新页面验证。</p>
}

export function validVersions(versions: LayoutVersion[], current: number, draft: boolean) {
  return Array.isArray(versions) && versions.length <= 3 && versions.every((item, i) =>
    Number.isSafeInteger(item?.version) && item.version >= 0 && item.version < (i ? versions[i - 1].version : current) &&
    (item.verified_at === null || (typeof item.verified_at === 'string' && Number.isFinite(Date.parse(item.verified_at)))) &&
    validChanges(item.changes, draft) &&
    typeof item.restore === 'string' && /^[0-9a-f]{64}$/.test(item.restore))
}

export function versionLabel(version: LayoutVersion) {
  return version.version ? '版本 ' + version.version : '旧版记录（未保存版本号）'
}

interface Props {
  name: string
  versions: LayoutVersion[]
  select: (version: LayoutVersion) => void
}

export function LessonVersions({ name, versions, select }: Props) {
  return <details className="w-full text-sm">
    <summary className="cursor-pointer">已验证的历史版式 · {versions.length} 个</summary>
    <p className="mt-2 text-xs text-muted-foreground">列出与当前版式不同的部分。回退后需要在两个新页面重新验证。</p>
    {versions.map(item => <div className="flex flex-wrap items-center justify-between gap-2 border-t py-2" key={item.version}>
      <div>
        <strong>{versionLabel(item)}</strong>
        {item.verified_at && <span className="text-xs text-muted-foreground"> · 验证于 {formatTimestamp(item.verified_at)}</span>}
        <p>差异 · {item.changes.map(tag => fields[tag]).join('、')}</p>
      </div>
      <Button aria-label={`回退${name}到${versionLabel(item)}`} onClick={() => select(item)} size="sm" variant="outline">回退到此版</Button>
    </div>)}
  </details>
}
