import { Button, host } from '@hermes/plugin-sdk'

const webProblems = [
  { pattern: /桌面未接收任务|COMMAND_EXPIRED/, text: '桌面端没有接到任务，这次没有执行。' },
  { pattern: /网页导航失败|GUEST_VIEW_MANAGER_CALL|BROWSER_UNAVAILABLE/, text: '网页没能打开。' }
]

export function webProblem(message: string) {
  return webProblems.find(item => item.pattern.test(message))?.text
}

interface ProblemRule {
  pattern: RegExp
  text: string
  label?: string
  path?: string
}

const known: ProblemRule[] = [
  ...webProblems,
  {
    pattern: /封面样式无效|请选择有效的自动配图方式/,
    text: '当前封面样式不可用。请打开稿件，重新选择封面样式或上传图片。'
  },
  {
    pattern: /401|鉴权失败|密钥无效|凭据不可用/i,
    text: 'AI 服务登录已失效，请重新连接。',
    label: '连接 AI 服务',
    path: '/settings?tab=providers'
  },
  {
    pattern: /TokenBudgetReached|达到.*预算|用量.*上限|额度不足/i,
    text: 'AI 用量或服务额度不足，请先核对余额和每日上限。',
    label: '查看用量',
    path: '/token-usage'
  },
  {
    pattern: /Worker Offline|执行器离线|登录状态失效|重新登录/i,
    text: '网页操作暂时不可用，请检查登录状态和桌面连接。',
    label: '检查运营平台',
    path: '/accounts'
  },
  {
    pattern: /超时|timeout|结果不明|结果待核对/i,
    text: '还没确认这次操作的结果。请先核对原记录，避免重复提交。',
    label: '查看执行记录',
    path: '/cron?tab=history'
  },
  {
    pattern: /素材.*授权|素材已撤回/i,
    text: '请确认图片的使用权限，再继续。',
    label: '查看图片素材',
    path: '/materials?tab=assets'
  },
  {
    pattern: /磁盘|ENOSPC/i,
    text: '磁盘空间不足，请先检查存储空间。',
    label: '存储与备份',
    path: '/operations/preferences?view=storage'
  },
  { pattern: /TOOL_ERROR|ValueError|TypeError|Traceback/i, text: '这一步没有完成，请查看原因后再处理。' }
]

export function readableError(error: string) {
  const raw = error.replace(/^(?:Error:\s*)?(?:Error invoking remote method '[^']+':\s*)?(?:Error:\s*)?/, '')
  const detail = raw.match(/^[45]\d\d:\s*(\{.*\})$/s)

  if (!detail) {return raw}

  try {
    const response = JSON.parse(detail[1])

    if (typeof response.detail === 'string' && response.detail.trim()) {return response.detail.trim()}
  } catch {return raw}

  return raw
}

export function simpleProblem(error: string) {
  return known.find(rule => rule.pattern.test(error))?.text || readableError(error)
}

export function Problem({ error, navigate = host.navigate }: { error: string; navigate?: (path: string) => void }) {
  const rule = known.find(item => item.pattern.test(error))

  return (
    <div className="space-y-1 text-sm">
      <div role="alert">{simpleProblem(error)}</div>
      {rule?.path && (
        <Button onClick={() => navigate(rule.path!)} variant="link">
          {rule.label}
        </Button>
      )}
      {rule && (
        <details>
          <summary className="cursor-pointer text-muted-foreground">查看原始提示</summary>
          <p className="break-words">{error}</p>
        </details>
      )}
    </div>
  )
}
