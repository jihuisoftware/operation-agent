const labels = {
  matched: '网页回复与已复核文字一致，署名和时间符合。',
  overlap: '网站时间精度不足，无法判断回复和草稿复核的先后。',
  different: '本人回复的文字与登记内容不一致，请回到网站核实。',
  conflict: '同一原评论出现了不同的回复记录，或之前的观察结果已变化。',
  earlier: '本人回复的标注时间早于草稿复核，无法证明本次是否发出。'
}

export interface SiteObservation {
  state: keyof typeof labels
  at: string
}

export function observationText(value: SiteObservation) {
  return Object.hasOwn(labels, value.state) ? labels[value.state] : '网页证据不足，请人工核对。'
}

export function canReopen(value?: SiteObservation | null) {
  return !value || value.state === 'earlier'
}
