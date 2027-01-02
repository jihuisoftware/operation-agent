interface Count {
  total: number
  changed: number
}

const groups = { sources: '平台资料', experience: '运营经验', trials: '跨期试验' }

const missing = {
  unrecorded: '这篇样稿未留存依据版本，请对照原始资料核对。',
  mismatch: '依据记录无法匹配当前样稿或账号，请核对原稿。',
  empty: '本篇没有可追踪的平台资料、运营经验或跨期试验。'
}

interface Recorded extends Record<keyof typeof groups, Count> {
  state: 'unchanged' | 'changed'
}

export type TrialBasis = Recorded | { state: keyof typeof missing }

export function basisWarning(basis?: TrialBasis) {
  return basis?.state === 'changed' || basis?.state === 'mismatch'
}

interface Props {
  basis: TrialBasis
  reported: boolean
}

export function TrialBasisReview({ basis, reported }: Props) {
  const warning = basisWarning(basis)

  return <section aria-label="写稿依据" className="space-y-1 border-l-2 border-foreground/20 pl-3 text-sm">
    <p className="font-medium">写稿依据</p>
    {'sources' in basis ? (
      <>
        <ul className="flex flex-wrap gap-x-4 gap-y-1">
          {(Object.keys(groups) as (keyof typeof groups)[]).map(key => {
            const { total, changed } = basis[key]

            if (!total) { return null }

            return <li className={changed ? 'font-medium' : 'text-muted-foreground'} key={key}>
              {groups[key]} {total} 条{changed > 0 && '，' + changed + ' 条需复核'}
            </li>
          })}
        </ul>
        {!warning && <p className="text-xs text-muted-foreground">已记录的依据版本未变化，不代表事实核验通过或已取得发布许可。</p>}
      </>
    ) : <p className="text-muted-foreground">{missing[basis.state]}</p>}
    {warning && <p role="status">{reported
      ? '已有发布登记，请核对平台原文和已有指标，不要重复发布。'
      : '请先到素材库或运营经验核对原始依据。若已发布，请核对已有作品，不要重复发布。'}</p>}
  </section>
}
