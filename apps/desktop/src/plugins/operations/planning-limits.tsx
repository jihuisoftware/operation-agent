export interface TopicLimits {
  topic_id: string
  topic: string
  notes: string[]
}

interface Props {
  day: string
  topics?: TopicLimits[]
}

export function PlanningLimits({ day, topics }: Props) {
  if (day || !topics?.length) {
    return null
  }

  return (
    <details className="space-y-2 text-sm">
      <summary className="cursor-pointer">执行条件待核对 · {topics.length} 个主题</summary>
      <p className="text-muted-foreground">调整待办不会启用业务、恢复技能或授权发布和评论。</p>
      {topics.map(item => (
        <section className="space-y-1" key={item.topic_id}>
          <h3 className="font-medium">{item.topic}</h3>
          <ul className="list-disc space-y-1 pl-5 text-muted-foreground">
            {item.notes.map(note => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </section>
      ))}
    </details>
  )
}
