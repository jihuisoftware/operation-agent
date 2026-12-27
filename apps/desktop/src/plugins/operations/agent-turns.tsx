import { modelRoleLabel, type ModelUsage, UsageFacts } from './overview-activity'

interface Tool {
  name: string
  calls: number
  issues: number
}

export interface AgentTurn {
  session: number
  number: number
  role: string
  phase: string | null
  lane: 'text' | 'vision'
  outcome: string
  input_chars: number | null
  output_fields: number | null
  tool_limit?: number | null
  usage: ModelUsage & { requests: number; followups: number; exempt: number }
  tools: Tool[]
}

const descriptions: Record<string, string> = {
  ops_source_search: '查找来源片段',
  ops_source_read: '核对来源原文',
  ops_published: '查阅已发布稿件',
  ops_collect_search: '检索公开资料',
  ops_metric_compare: '比较同口径指标',
  ops_plan_feedback: '查看计划反馈',
  ops_note_detail: '核对候选笔记',
  ops_comment_history: '查询评论历史',
  ops_verify_public: '核对公开证据',
  ops_industry_history: '查阅行业分析',
  ops_learn_search: '检索学习资料'
}

const phases: Record<string, string> = {
  writing_outline: '策划提纲',
  writing_draft: '撰写正文',
  writing_revision: '修订正文',
  writing_shorten: '压缩稿件'
}

const outcomes: Record<string, string> = {
  structured: '已返回结构化结果',
  invalid_output: '返回格式不符',
  invalid_fields: '结果未通过字段校验',
  cancelled: '已取消',
  interrupted: '运行中断',
  scope_changed: '授权范围已变化',
  evidence_changed: '决策依据已变化，保留原计划',
  authentication: '模型认证未通过',
  timeout: '请求超时',
  network: '连接失败',
  sleep: '系统休眠中断',
  service: '模型服务异常',
  limit: '达到会话限制',
  failed: '调用失败'
}

function label(names: Record<string, string>, key: string, fallback: string) {
  return Object.hasOwn(names, key) ? names[key] : fallback
}

function ToolCount({ tool }: { tool: Tool }) {
  const name = label(descriptions, tool.name, '未识别的工具')
  const count = tool.calls ? '调用 ' + tool.calls + ' 次' : '未调用'

  return (
    <li>
      {name} · {count}
      {tool.issues > 0 && '，未完成 ' + tool.issues + ' 次'}
    </li>
  )
}

function Turn({ turn }: { turn: AgentTurn }) {
  const { usage } = turn
  const kind = turn.phase ? label(phases, turn.phase, modelRoleLabel(turn.role)) : modelRoleLabel(turn.role)
  const lane = turn.lane === 'vision' ? '视觉' : '文字'
  const counts = [lane + '调用 ' + usage.requests + ' 次']

  if (usage.followups) {
    counts.push('追加 ' + usage.followups + ' 次')
  }

  if (usage.exempt) {
    counts.push('不占日常额度 ' + usage.exempt + ' 次')
  }

  const fields = []

  if (turn.input_chars !== null) {
    fields.push('本轮业务输入 ' + turn.input_chars.toLocaleString() + ' 字符')
  }

  if (turn.output_fields !== null) {
    fields.push('返回 ' + turn.output_fields + ' 个字段')
  }

  return (
    <li className="space-y-2 border-l-2 pl-3">
      <div className="flex flex-wrap justify-between gap-1">
        <strong className="font-medium text-foreground">
          会话 {turn.session} · 第 {turn.number} 轮 · {kind}
        </strong>
        <span>{label(outcomes, turn.outcome, '结果待核对')}</span>
      </div>
      {fields.length > 0 && <p>{fields.join(' · ')}</p>}
      <div className="space-y-0.5">
        <p>{counts.join(' · ')}</p>
        <UsageFacts item={usage} />
      </div>
      {turn.tools.length > 0 && (
        <div>
          <p className="font-medium text-foreground">本轮登记的只读工具</p>
          {turn.tool_limit === 0 && <p>本轮仅生成结果，不执行工具。</p>}
          {turn.tool_limit != null && turn.tool_limit > 0 && <p>开始时最多可调用 {turn.tool_limit} 次。</p>}
          <ul className="grid gap-x-3 gap-y-0.5 @[36rem]:grid-cols-2">
            {turn.tools.map(tool => (
              <ToolCount key={tool.name} tool={tool} />
            ))}
          </ul>
        </div>
      )}
    </li>
  )
}

export function AgentTurns({ turns = [], missing = 0 }: { turns?: AgentTurn[]; missing?: number }) {
  if (!turns.length && !missing) {
    return null
  }

  return (
    <details>
      <summary className="cursor-pointer py-1 font-medium text-foreground">专用助手会话 · {turns.length} 轮</summary>
      <section aria-label="专用助手回执" className="space-y-3 pl-1">
        <p>
          每轮用量已计入本次执行。未完成的工具调用包括权限拒绝、资料不可用及执行失败。稿件审核和发布结果请单独核对。
        </p>
        {missing > 0 && <p>另有 {missing} 轮缺少会话回执，无法核对工具或结果。</p>}
        <ol className="space-y-4">
          {turns.map(turn => (
            <Turn key={turn.session + '-' + turn.number} turn={turn} />
          ))}
        </ol>
      </section>
    </details>
  )
}
