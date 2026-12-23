export const collectionSummaryZh = {
  scored: (count: number) => ` · 已评分 ${count} 条`,
  // Older batches used a fixed threshold and did not record it.
  criteria: (minimum = 70) =>
    `每个链接当天最多尝试两次。初筛达到 ${minimum} 分即可进入读取队列。未尝试的候选可能尚未评分、分数不足、暂缓读取或超出额度。`
}
