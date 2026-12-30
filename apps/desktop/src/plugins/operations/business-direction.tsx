import { DataDialog } from './data-dialog'
import { type MetricSample, SampleTime } from './metric-samples'

interface Influence {
  conflicts?: number[]
  latest_samples?: (MetricSample | null)[]
  account_id?: string
  windows?: string[]
  window_hours?: number
  missing?: number[]
  dimension: string
  name: string
  definition: string
  platform: string
  value: number | null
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

  if (!topics?.length) {return null}
  const focus = topics.find(topic => topic.topic_id === strategy?.focus) || topics[0]

  return (
    <section className="space-y-3 border-b pb-4">
      <h2 className="font-medium">当前重点 · {focus.topic}</h2>
      <p>
        {focus.reason}。{focus.direction}。
      </p>
      {topics.map(topic => (
        <DataDialog key={topic.topic_id} label={topic.topic+' · 查看数据'} title={topic.topic}>
          <p>{topic.reason}</p>
          <div className="space-y-2 py-2 text-sm">
            <p>{topic.goal}</p>
            {topic.feedback && <p>{topic.feedback}</p>}
            {topic.quality && <p className={topic.caution ? 'font-semibold' : ''}>{topic.quality}</p>}
            {topic.publish_at && <p>最早排期 {new Date(topic.publish_at).toLocaleString('zh-CN')}</p>}
            {topic.signals.length ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <caption className="text-left text-muted-foreground">
                    按同账号、同口径和同观察时长比较，每篇每期取最新记录。缺失读数不计入均值。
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
                        key={JSON.stringify([signal.platform, signal.account_id, signal.name, signal.definition, signal.unit, signal.window_hours])}
                      >
                        <td className="p-2">{signal.dimension}</td>
                        <td className="p-2">
                          {signal.platform} {signal.account_id} {signal.name} · {signal.definition}
                          <p className="text-xs">{signal.window_hours ? `观察 ${signal.window_hours} 小时` : '观察时长未记录'}</p>
                          {signal.windows && <p className="text-xs text-muted-foreground">{signal.windows[0]} 至 {signal.windows[2]}</p>}
                        </td>
                        <td className="p-2">
                          {signal.previous === null ? '暂无数据' : signal.previous + signal.unit}
                          <SampleTime latest sample={signal.latest_samples?.[0]} />
                        </td>
                        <td className="p-2">
                          {signal.value === null ? '暂无数据' : signal.value + signal.unit}
                          <SampleTime latest sample={signal.latest_samples?.[1]} />
                        </td>
                        <td className="p-2">
                          <p>有效 {signal.samples.join(' / ')}</p>
                          {signal.missing && <p>缺失 {signal.missing.join(' / ')}</p>}
                          {signal.conflicts?.some(Boolean) && <p>其中读数冲突 {signal.conflicts.join(' / ')}</p>}
                        </td>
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
        </DataDialog>
      ))}
    </section>
  )
}
