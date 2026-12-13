interface Influence {
  account_id?: string
  windows?: string[]
  dimension: string
  name: string
  definition: string
  platform: string
  value: number
  previous: number | null
  unit: string
  samples: number[]
}

interface TopicDirection {
  topic_id: string
  topic: string
  day: string
  reason: string
  goal: string
  direction: string
  feedback?: string
  quality?: string
  caution?: boolean
  publish_at?: string
  signals: Influence[]
}

export interface Strategy {
  focus?: string
  topics?: TopicDirection[]
}

export function BusinessDirection({ strategy }: { strategy?: Strategy }) {
  const topics = strategy?.topics
  if (!topics?.length) return null
  const focus = topics.find(topic => topic.topic_id === strategy?.focus) || topics[0]
  return (
    <section className="space-y-3 border-b pb-4">
      <h2 className="font-medium">当前重点 · {focus.topic}</h2>
      <p>
        {focus.reason}。{focus.direction}。
      </p>
      {topics.map(topic => (
        <details key={topic.topic_id}>
          <summary className="cursor-pointer">
            {topic.topic} · {topic.reason}
          </summary>
          <div className="space-y-2 py-2 text-sm">
            <p>{topic.goal}</p>
            {topic.feedback && <p>{topic.feedback}</p>}
            {topic.quality && <p className={topic.caution ? 'font-semibold' : ''}>{topic.quality}</p>}
            {topic.publish_at && <p>最早排期 {new Date(topic.publish_at).toLocaleString('zh-CN')}</p>}
            {topic.signals.length ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <caption className="text-left text-muted-foreground">
                    按稿件计算均值，每篇每期采用最后一次记录
                  </caption>
                  <thead>
                    <tr>
                      {['维度', '指标与口径', '前七天', '近七天', '篇数（前 / 后）'].map(name => (
                        <th className="p-2" key={name}>
                          {name}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {topic.signals.map(signal => (
                      <tr
                        className="border-t"
                        key={JSON.stringify([signal.platform, signal.account_id, signal.name, signal.definition, signal.unit])}
                      >
                        <td className="p-2">{signal.dimension}</td>
                        <td className="p-2">
                          {signal.platform} {signal.account_id} {signal.name} · {signal.definition}
                          {signal.windows && <p className="text-xs text-muted-foreground">{signal.windows[0]} 至 {signal.windows[2]}</p>}
                        </td>
                        <td className="p-2">{signal.previous === null ? '暂无数据' : signal.previous + signal.unit}</td>
                        <td className="p-2">
                          {signal.value}
                          {signal.unit}
                        </td>
                        <td className="p-2">{signal.samples.join(' / ')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p>暂时没有可比的账号指标。</p>
            )}
            <p>{topic.direction}</p>
          </div>
        </details>
      ))}
    </section>
  )
}
