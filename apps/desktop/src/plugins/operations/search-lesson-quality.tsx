interface Counts {
  started: number
  success: number
  empty: number
  no_results?: number
  same_results?: number
  failed: number
  paused: number
  takeover: number
  blocked: number
  unknown: number
  running: number
}

export interface SearchQuality {
  trial?: Counts
  search?: Counts
}

function ResultLine({ label, counts }: { label: string; counts: Counts }) {
  const { started, success, empty, failed, paused, takeover, blocked, unknown, running } = counts
  const pct = Math.round(success * 1000 / started) / 10
  const rate = pct === 100 && success < started ? '超过 99.9%' : pct + '%'

  const causes = [
    counts.no_results && `${counts.no_results} 次没有结果`,
    counts.same_results && `${counts.same_results} 次结果与第一次相同`
  ].filter(Boolean).join('，')

  return <div>
    <p className="font-medium">{label} · 成功 {success}/{started} 次（{rate}）</p>
    <p className="text-muted-foreground">
      失败 {failed} · 主动暂停 {paused} · 人工接管 {takeover} · 安全拦截 {blocked} · 未确认 {unknown} · 进行中 {running}
    </p>
    {empty > 0 && <p className="text-muted-foreground">成功中有 {empty} 次为空结果</p>}
    {causes && <p className="text-muted-foreground">失败中有 {causes}</p>}
  </div>
}

export function VersionQuality({ quality }: { quality?: SearchQuality }) {
  if (!quality?.trial?.started && !quality?.search?.started) {
    return <p className="text-xs text-muted-foreground">此版本暂无运行统计</p>
  }

  return <div className="space-y-1 text-xs">
    {Boolean(quality.trial?.started) && <ResultLine counts={quality.trial!} label="试跑" />}
    {Boolean(quality.search?.started) && <ResultLine counts={quality.search!} label="单次搜索" />}
  </div>
}
