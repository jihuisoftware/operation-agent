import { Button, Checkbox, Input, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { workerRequestTimeout } from '../browser-timeouts'
import { commentInbox, type CommentTarget } from '../comment-inbox'
import { $assistantRequest, type LoginOwner, sameLoginOwner } from '../login-state'
import { reviewedDraft } from '../manual-site-session'
import type { Api, Guest, OperationsState } from '../types'
import { $workspaces, ownerKey, scopePath } from '../workspace-state'

import { type Goal, observe, parse, perform } from './assistant'
import type { Candidate } from './controls'
import { DraftLesson } from './draft-lesson'
import { guardedScreenshot } from './fallback'
import { NotificationLesson } from './notification-lesson'
import { NotificationOrigin } from './notification-origin'
import { Experience } from './report'
import { digest, inspect } from './surface'

export interface WebTools {
  ctx: PluginContext
  owner: LoginOwner
  worker: string
  acquire: (allowInterrupt?: () => boolean) => Promise<boolean>
  release: () => Promise<void>
}
interface Props extends WebTools {
  site: string
  guest: Guest
  home: string
  visible: boolean
}

export function WebAssistant(props: Props) {
  const state = useValue($workspaces)[ownerKey(props.owner)]
  const scope = state?.selected
  const epoch = state?.catalog?.run_epoch
  const owner = state?.catalog?.businesses.find(b => b.id === scope?.business_id)

  if (
    !props.visible ||
    !scope ||
    !owner ||
    owner.archived ||
    owner.account !== props.owner.account_id ||
    !props.home.startsWith('https://') ||
    state.catalog?.current_business_id !== scope.business_id
  ) {
    return null
  }

  const api: Api = (path, body, method) =>
    props.ctx.rest(scopePath(path, scope), {
      owner: props.owner,
      method: method || (body ? 'POST' : 'GET'),
      body,
      timeoutMs: workerRequestTimeout(path)
    })

  const key = JSON.stringify([props.worker, scope, epoch, props.site, props.home])

  return <Tools {...props} api={api} key={key} />
}

function Tools({ api, guest, worker, site, home, acquire, release, owner }: Props & { api: Api }) {
  const [goal, setGoal] = useState('发现入口')
  const [lines, setLines] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [visual, setVisual] = useState(false)
  const [error, setError] = useState('')
  const [links, setLinks] = useState<Candidate[]>([])
  const [open, setOpen] = useState(false)
  const [lesson, setLesson] = useState<'draft' | 'notification' | CommentTarget>()
  const request = useValue($assistantRequest)
  const inbox = commentInbox(owner, site, home)
  useEffect(() => {
    if (request?.platform === site && sameLoginOwner(request.owner, owner)) {
      $assistantRequest.set(null)

      const assistantScope = request.draftScope ?? request.commentScope

      if (assistantScope) {
        if (assistantScope !== inbox?.key || request.url !== home || busy) {return}
        setPlan(null)
        setLinks([])
        setVisual(false)
        setLesson(request.draftScope ? 'draft' : request.commentTarget ?? 'notification')
      }

      setOpen(true)
    }
  }, [request, owner, site, home, inbox?.key, busy])

  const run = useRef(0)

  const [plan, setPlan] = useState<{
    steps: Goal[]
    goal: string
    version: number
    generation: number
    url: string
    identity: string
    key: string
    names: string[]
  } | null>(null)

  useEffect(
    () => () => {
      run.current++
    },
    [guest]
  )
  const append = (line: string) => setLines(old => [...old, line])

  const start = async (demo?: Candidate) => {
    if (busy) {
      return
    }

    const serial = ++run.current

    const guard = () => {
      if (serial !== run.current || !guest.isConnected || guest.closest('[inert]')) {
        throw Error('任务已停止或不在当前页面')
      }
    }

    setBusy(true)
    setError('')
    setLines([])
    setLinks([])
    setVisual(false)
    let authorized = false
    let currentStep: Goal | undefined

    const canDemonstrate = () =>
      Boolean(
        authorized &&
        currentStep &&
        ['open', 'login'].includes(currentStep.kind) &&
        guest.isConnected &&
        new URL(guest.getURL()).origin === new URL(home).origin
      )

    let accepted: typeof plan = null
    let receipt: Record<string, unknown> | undefined

    try {
      const state = await api<OperationsState>('/policy')
      guard()

      const local = state.policy.publish_method !== 'hybrid'

      if (!(await acquire(() => false))) {
        throw Error('当前有任务正在执行，请稍后重试')
      }

      guard()
      const binding = { site, worker, version: state.version, local }
      const lease = await api<{ generation: number }>('/worker/web-check', binding)
      const scope = { ...binding, generation: lease.generation }

      const check = async () => {
        guard()
        await api('/worker/web-check', scope)
        guard()
      }

      const context = {
        guest,
        api,
        binding: scope,
        guard,
        check,
        origin: new URL(home).origin,
        visual,
        progress: (text: string) => {
          guard()
          append(text)
        }
      }

      append(local ? '普通模式 · 仅使用本地控件' : '混合模式 · 优先使用已验证经验和本地控件')
      let view = await observe(context)
      authorized = true
      const identity = view.identity

      const resolveSteps = async () => {
        let steps = parse(goal, site)

        if (!steps) {
          if (local) {
            throw Error('本地没有识别出完整步骤。可分步输入，或在「日常操作」改用混合模式进行模型规划。')
          }

          if (
            plan &&
            plan.goal === goal &&
            plan.generation === lease.generation &&
            plan.version === state.version &&
            plan.url === guest.getURL() &&
            plan.identity === identity
          ) {
            steps = plan.steps
            accepted = plan
            receipt = { ...scope, key: plan.key, goal, steps: plan.names }
            setPlan(null)
          } else {
            const url = guest.getURL()

            if (view.privatePage || view.login === 'verification') {
              throw Error('请先完成登录或验证，未发送目标')
            }

            const key = await digest([new URL(url).origin, new URL(url).pathname, identity])

            const getPlan = (extra?: Record<string, unknown>) =>
              api<{ steps: string[]; source: string; unresolved?: boolean }>('/worker/web-plan', {
                ...scope,
                goal,
                key,
                ...extra
              })

            const propose = async () => {
              const result = await getPlan()

              if (!result.unresolved) {
                return result
              }

              context.progress('结构模型 · 未生成可执行步骤')

              if (!visual || view.visualBlocked || !guest.capturePage) {
                throw Error('未获得可用的网页计划。视觉分析需要本轮截图许可和可安全截图的页面。')
              }

              const image = await guardedScreenshot(guest, view, () => observe(context), check)

              return getPlan(image)
            }

            const result = await propose()
            await check()

            if (guest.getURL() !== url || (await observe(context)).identity !== identity) {
              throw Error('规划期间页面或账号已变化')
            }

            const proposed = parse(result.steps.join('，'), site)

            if (!proposed || proposed.some(s => ['post', 'comment'].includes(s.kind))) {
              throw Error('未取得可核验的只读计划')
            }

            setPlan({
              steps: proposed,
              goal,
              generation: lease.generation,
              version: state.version,
              url,
              identity,
              key,
              names: result.steps
            })
            append(
              (result.source === 'memory' ? '复用计划' : result.source === 'vision' ? '视觉模型建议' : '模型建议') +
                ' · ' +
                result.steps.join(' → ') +
                '。确认后执行。'
            )

            return
          }
        }

        return steps
      }

      const executeSteps = async (steps: Goal[]) => {
        for (const [i, step] of steps.entries()) {
          await check()
          view = await observe(context)

          if (identity && identity !== view.identity) {
            throw Error('当前账号已变化')
          }

          currentStep = step

          if (demo && (steps.length !== 1 || !['open', 'login'].includes(step.kind))) {
            throw Error('请只输入一个打开入口的目标进行示范')
          }

          const summary = await perform(context, step, view, demo)
          guard()
          append(i + 1 + ' · ' + (step.kind === 'search' ? '站内搜索' : step.name) + ' · ' + summary)

          if (step.kind === 'discover' || step.kind === 'list') {
            setLinks(view.controls.filter(c => c.name).slice(0, 20))
          }

          if (step.kind === 'login' || step.kind === 'comment') {
            break
          }
        }
      }

      const steps = await resolveSteps()

      if (!steps) {
        return
      }

      await executeSteps(steps)

      if (accepted && receipt) {
        await check()
        const saved = await api<{ saved: boolean }>('/worker/web-plan-result', { ...receipt, ok: true })

        if (saved.saved) {
          append('已记住核验通过的常用步骤')
        }
      }
    } catch (e) {
      if (serial === run.current) {
        if (receipt) {
          await api('/worker/web-plan-result', { ...receipt, ok: false }).catch(() => undefined)
        }

        setError(e instanceof Error ? e.message : String(e))

        try {
          if (canDemonstrate()) {
            const view = await inspect(guest, {
              kind: currentStep?.kind === 'login' ? 'login' : 'links',
              url: guest.getURL()
            })

            guard()

            if (!view.privatePage) {
              setLinks(view.controls.filter(c => c.name).slice(0, 20))
            }
          }
        } catch {
          setLinks([])
        }
      }
    } finally {
      if (serial === run.current) {
        setBusy(false)
      }
    }
  }

  const stop = () => {
    run.current++
    setBusy(false)
    setError('已停止后续操作，已发出的请求仍可能返回')
  }

  const props = {acquire, api, back: () => setLesson(undefined),guest,home,inbox,release,site,worker}

  return (
    <div className="shrink-0 border-b text-xs">
      <Button
        onClick={() => {
          if (busy) {
            stop()
          }

          setOpen(!open)
        }}
        size="sm"
        variant="link"
      >
        {open ? '收起网页助手' : '网页助手 · 探索与学习'}
      </Button>
      {open && lesson && <div className="max-h-72 overflow-auto px-3 pb-3">
        {typeof lesson === 'object'
          ? <NotificationOrigin {...props} key={lesson.match} target={lesson} />
          : lesson === 'notification' ? <NotificationLesson {...props} />
            : <DraftLesson {...props} onReviewed={() => reviewedDraft(owner, site, home, inbox?.key)} />}
      </div>}
      {open && !lesson && (
        <div className="max-h-72 space-y-2 overflow-auto px-3 pb-3">
          <p className="text-muted-foreground">
            普通模式使用本地控件。混合模式会复用经验，必要时将目标文字或精简栏目名交给模型。不会发布或发送。
          </p>
          <Input
            aria-label="网页操作目标"
            disabled={busy}
            maxLength={300}
            onChange={e => {
              setGoal(e.target.value)
              setPlan(null)
            }}
            placeholder="例如 检查登录，进入活动页面"
            value={goal}
          />
          <label className="flex items-center gap-2">
            <Checkbox checked={visual} disabled={busy} onCheckedChange={v => setVisual(v === true)} />
            仅本轮允许混合模式在结构分析失败后发送网页截图。截图可能包含个人信息，登录表单和验证页会跳过。
          </label>
          <div className="flex flex-wrap gap-1">
            {[
              '检查登录',
              '打开登录页',
              '发现入口',
              '读取列表',
              '进入创作中心',
              '查看表单',
              ...(site === 'xiaohongshu' ? ['随便进入一个帖子，找到评论按钮，并点击但不发评论。'] : [])
            ].map(text => (
              <Button
                disabled={busy}
                key={text}
                onClick={() => {
                  setGoal(text)
                  setPlan(null)
                }}
                size="sm"
                variant="ghost"
              >
                {text.length > 10 ? '打开空评论框' : text}
              </Button>
            ))}
          </div>
          <div className="flex flex-wrap gap-2">
            {site.startsWith('manual-') && (['draft', 'notification'] as const).map(type => (
              <Button disabled={busy} key={type} onClick={() => {
                setPlan(null)
                setVisual(false)
                setLinks([])
                setLesson(type)
              }} size="sm" variant="outline">{type === 'draft' ? '学习草稿字段' : '学习评论通知'}</Button>
            ))}
            {busy ? (
              <Button onClick={stop} size="sm">
                停止
              </Button>
            ) : (
              <Button onClick={() => void start()} size="sm">
                {plan ? '确认执行' : '接管并执行'}
              </Button>
            )}
            <Button
              disabled={busy}
              onClick={() => {
                setPlan(null)
                void release()
                  .then(() => append('已结束接管'))
                  .catch(e => setError(String(e)))
              }}
              size="sm"
              variant="outline"
            >
              结束接管
            </Button>
          </div>
          <div role="status">
            {lines.map((line, i) => (
              <p key={i}>{line}</p>
            ))}
          </div>
          {error && (
            <p className="text-destructive" role="alert">
              {error}
            </p>
          )}
          {!!links.length && (
            <details>
              <summary>可用栏目与人工示范（{links.length}）</summary>
              <p>选择与当前任务对应的入口。混合模式核验成功后会记住它。</p>
              {links.map((c, i) => (
                <Button disabled={busy} key={i} onClick={() => void start(c)} size="sm" variant="link">
                  {c.name}
                  {links.filter(item => item.name === c.name).length > 1 ? '（第 ' + (i + 1) + ' 项）' : ''}
                </Button>
              ))}
            </details>
          )}
          <Experience api={api} />
        </div>
      )}
    </div>
  )
}
