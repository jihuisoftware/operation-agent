export interface DocumentCoverage {
  complete: boolean
  segments_total: number
  segments_completed: number
  reused_segments?: number
  reused_batches?: number
  reused_groups?: number[][]
}

function validGroup(group: number[], total: number) {
  return Array.isArray(group) && group.length > 0 && group.every((n, index) =>
    Number.isSafeInteger(n) && n > 0 && n <= total && (!index || n > group[index - 1]))
}

function positions(coverage: DocumentCoverage) {
  const { complete, segments_total: total, segments_completed: done, reused_groups: groups } = coverage

  if (!complete || !Number.isSafeInteger(total) || done !== total || !Array.isArray(groups) ||
      groups.length !== coverage.reused_batches || !groups.length) { return }

  const seen = new Set<number>()

  for (const group of groups) {
    if (!validGroup(group, total)) { return }

    for (const n of group) {
      if (seen.has(n)) { return }
      seen.add(n)
    }
  }

  if (seen.size !== coverage.reused_segments) { return }

  const fresh = []
  let next = 1

  for (const n of [...seen].sort((a, b) => a - b)) {
    if (n > next) { fresh.push(range(next, n - 1)) }
    next = n + 1
  }

  if (next <= total) { fresh.push(range(next, total)) }

  return { groups, fresh }
}

function range(start: number, end: number) {
  return start === end ? String(start) : `${start}–${end}`
}

export function OrganizationCoverage({ coverage }: { coverage: DocumentCoverage }) {
  if (coverage.segments_total <= 1) { return null }
  const parts = positions(coverage)

  return <div className="space-y-1 text-xs text-muted-foreground">
    <p>已整理 {coverage.segments_completed} / {coverage.segments_total} 段。
      {!!coverage.reused_segments && <span>其中 {coverage.reused_segments} 段沿用同一来源上版的整理结果，汇总已按本版原文顺序更新。</span>}
    </p>
    {parts && <details>
      <summary className="cursor-pointer">核对分段范围</summary>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-2">
        <dt>本版整理</dt>
        <dd>{parts.fresh.length ? `第 ${parts.fresh.join('、')} 段` : '全部沿用'}</dd>
        <dt>沿用上版</dt>
        <dd className="flex flex-wrap gap-1">
          {parts.groups.map(group => <span className="rounded bg-muted px-1.5 py-0.5" key={group[0]}>第 {group.join('、')} 段</span>)}
        </dd>
      </dl>
      <p className="mt-2">段号按本版整理顺序排列。每组沿用的段落来自同一次请求。</p>
    </details>}
  </div>
}
