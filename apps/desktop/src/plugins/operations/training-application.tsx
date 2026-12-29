interface WritingRule {
  写法: string
  范围: string
  状态?: string
  支持篇数?: number
}

export interface TrainingApplication {
  rules: WritingRule[]
  candidates: WritingRule[]
  feedback: { title: string; score: number; comments: string[] }[]
  examples: { title?: string; score?: number; scene: string }[]
}

export function TrainingRecord({ report }: { report: TrainingApplication }) {
  const rules = [...report.rules, ...report.candidates]
  const used = rules.length + report.feedback.length + report.examples.length

  return (
    <details className="space-y-2 text-sm">
      <summary className="cursor-pointer font-medium">
        训练成果应用记录
        <span className="ml-2 text-xs font-normal text-muted-foreground">
          {used ? `${rules.length} 条写法 · ${report.feedback.length} 组批改 · ${report.examples.length} 篇参考` : '未使用训练参考'}
        </span>
      </summary>
      {!used ? (
        <p className="text-muted-foreground">生成初稿时没有匹配的训练写法、批改意见或范文。</p>
      ) : (
        <div className="space-y-3 break-words">
          <p className="text-xs text-muted-foreground">以下内容已提供给初稿写作模型，不代表逐条采纳。后续修改不会更新这份记录。</p>
          {rules.length > 0 && (
            <section>
              <h4 className="font-medium">写作记忆</h4>
              {rules.map((rule, index) => (
                <p key={index}>
                  {rule.写法}
                  <span className="ml-2 text-xs text-muted-foreground">
                    {rule.状态 ?? '候选 · 弱参考'} · {rule.范围}{rule.支持篇数 ? ` · ${rule.支持篇数} 篇支持` : ''}
                  </span>
                </p>
              ))}
            </section>
          )}
          {report.feedback.length > 0 && (
            <section>
              <h4 className="font-medium">批改意见</h4>
              {report.feedback.map((item, index) => (
                <p key={index}>《{item.title}》{item.score} 星：{item.comments.join('；')}</p>
              ))}
            </section>
          )}
          {report.examples.length > 0 && (
            <section>
              <h4 className="font-medium">表达参考</h4>
              {report.examples.map((item, index) => (
                <p key={index}>
                  {item.title ? `《${item.title}》` : item.scene} · {item.score ? `${item.score} 星训练稿` : '指定范文'}
                </p>
              ))}
            </section>
          )}
        </div>
      )}
    </details>
  )
}
