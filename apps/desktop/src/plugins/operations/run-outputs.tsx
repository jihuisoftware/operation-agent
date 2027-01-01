import type { RunOutput } from './run-receipt-types'

const creativeTopics = {
  sources: '选题依据',
  candidates: '候选合计',
  reused: '复用候选',
  writable: '可自动写',
  manual_only: '仅手动选用',
  needs_material: '待补素材',
  needs_judgment: '待本人判断',
  skipped: '本轮跳过'
}

const indicators: Record<string, Record<string, string>> = {
  research: {
    attempted: '读取尝试',
    succeeded: '成功读取',
    new: '新增资料',
    duplicate_content: '正文重复',
    failed: '读取失败'
  },
  organize: {
    total: '整理范围',
    added: '本轮新整理',
    reused: '复用整理',
    reused_batches: '复用分段批次',
    reused_segments: '复用长文段落',
    organized: '已整理',
    usable: '相关资料',
    format_incomplete: '部分字段缺失',
    pending: '待整理'
  },
  topics: { sources: '选题依据', candidates: '有效候选', reused: '复用候选' },
  content: {
    generated: '生成新稿',
    reused: '复用稿件',
    ready: '通过成稿检查',
    reviewed: '有自动审核结论',
    approved: '自动审核通过'
  }
}

export function outputRows(stage: string, output?: RunOutput | null) {
  const metrics = stage === 'topics' && output?.counts.writable !== undefined ? creativeTopics : indicators[stage]

  const rows = Object.entries(metrics ?? {}).map(([key, label]) => [
    label,
    output?.counts[key]?.toLocaleString() ?? '未留存'
  ])

  if (stage === 'content') {
    rows.push(['正文平均分', output?.scores.text ?? '未留存'], ['图片平均分', output?.scores.visual ?? '未留存'])
  }

  return rows
}

export function RunOutputs({ stage, output }: { stage: string; output?: RunOutput | null }) {
  if (!output) {
    return null
  }

  return (
    <section aria-label="本次产出" className="mt-2 space-y-1 border-t py-2">
      <h5 className="font-medium text-foreground">本次产出</h5>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 tabular-nums">
        {outputRows(stage, output).map(([label, value]) => (
          <div className="flex flex-wrap justify-between gap-x-1" key={label}>
            <dt>{label}</dt>
            <dd className="font-medium text-foreground">{value}</dd>
          </div>
        ))}
      </dl>
      {stage === 'content' && (
        <p>
          {output.counts.ready === 0 ? '本次稿件未通过成稿检查。' : '按执行结束时的稿件和检查结果记录。'}
          审核通过不代表已发布。
        </p>
      )}
      {stage === 'organize' && <p>整理范围包含历史资料，已整理和相关资料按该次执行结束时统计。</p>}
      {stage === 'topics' && output.counts.writable !== undefined && <p>
        按当次选题判断记录。候选合计包含暂缓或跳过的题，复用数量不另计。后续手选不会改写此处记录。
      </p>}
    </section>
  )
}
