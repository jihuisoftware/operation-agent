import type { Guest } from '../types'

import { type Goal, observe, perform, UnresolvedStep } from './assistant'
import type { Candidate, Surface } from './controls'

interface Position {
  guest: Guest
  url: string
  documentTime: number
  generation: number
  version: number
  identity: string
  selected: string
}

export interface StepCheckpoint {
  position: Position
  steps: Goal[]
  index: number
  goal: string
  expires: number
}

interface Task {
  context: Parameters<typeof perform>[0]
  steps: Goal[]
  goal: string
  identity: string
  generation: number
  version: number
  resume: StepCheckpoint | null
  demo?: Candidate
  starting: (step: Goal) => void
  checkpoint: (value: StepCheckpoint) => void
  links: (items: Candidate[]) => void
}

function position(task: Task, view: Surface): Position | null {
  if (
    !view.identity ||
    view.login !== 'logged_in' ||
    view.privatePage ||
    view.loginPage ||
    !view.documentTime ||
    !Number.isFinite(view.documentTime)
  ) {
    return null
  }

  const { guest } = task.context

  return {
    guest,
    url: guest.getURL(),
    documentTime: view.documentTime,
    identity: view.identity,
    version: task.version,
    generation: task.generation,
    selected: JSON.stringify(view.controls.filter(control => control.selected).map(c => [c.role, c.name, c.path]))
  }
}

function samePage(before: Position, now: Position | null) {
  return (
    now &&
    before.guest === now.guest &&
    before.url === now.url &&
    before.documentTime === now.documentTime &&
    before.generation === now.generation &&
    before.version === now.version &&
    before.identity === now.identity &&
    before.selected === now.selected
  )
}

async function attempt(task: Task, index: number, view: Surface) {
  const { context, steps, demo, resume } = task
  const first = index === (resume?.index ?? 0)
  const step = steps[index]
  const here = position(task, view)

  if (
    resume &&
    first &&
    (resume.goal !== task.goal || performance.now() >= resume.expires || !samePage(resume.position, here))
  ) {
    throw Error('页面、账号或接管状态已变化，原步骤已失效，请重新核对目标。')
  }

  if (task.identity && task.identity !== view.identity) {
    throw Error('当前账号已变化')
  }

  task.starting(step)

  if (demo && first && ((!resume && steps.length !== 1) || !['open', 'login'].includes(step.kind))) {
    throw Error('请只示范当前要打开的入口')
  }

  try {
    return await perform(context, step, view, first ? demo : undefined)
  } catch (error) {
    // Only retry a verified read or a lookup that failed before any click.
    if (error instanceof UnresolvedStep && index > 0 && here) {
      await context.check()
      const live = await observe(context)

      if (samePage(here, position(task, live))) {
        task.checkpoint({ position: here, goal: task.goal, steps, index, expires: performance.now() + 120000 })
      }
    }

    throw error
  }
}

export async function executeSteps(task: Task) {
  const { context, steps } = task

  for (let i = task.resume?.index ?? 0; i < steps.length; i++) {
    await context.check()
    const view = await observe(context)
    const step = steps[i]
    const summary = await attempt(task, i, view)
    context.guard()
    context.progress?.(i + 1 + ' · ' + (step.kind === 'search' ? '站内搜索' : step.name) + ' · ' + summary)

    if (step.kind === 'discover' || step.kind === 'list') {
      task.links(view.controls.filter(c => c.name).slice(0, 20))
    }
  }
}
