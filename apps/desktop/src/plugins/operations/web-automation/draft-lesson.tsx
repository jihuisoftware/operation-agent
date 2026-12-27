import {
  Button,
  Checkbox,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle
} from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { type DraftObservation, observationText } from '../draft-observation'
import type { Api, Guest } from '../types'

import { discoverEntries, type Discovery, DraftEntries, type EntryRequest } from './draft-entries'
import { type DraftRule, type DraftSample, inspectDraft } from './draft-fields'
import { type DraftCatalog, DraftHistory, type HistoryRequest, loadDraftCatalog } from './draft-history'
import { fieldCount, fieldLimit } from './draft-length'
import { comparePublicPage, inspectPublicPage, type PublicAction, type PublicChoice, PublicDecision } from './draft-public'
import { purposes } from './draft-route'
import { type DraftField, fillDraft, locateDraftField, type Preview, previewDraft, type TransferContext, uncertain } from './draft-transfer'
import { type Edit, LessonLibrary, managementNotice } from './lesson-library'
import { current } from './surface'

interface Props {
  api: Api
  guest: Guest
  site: string
  worker: string
  home: string
  acquire: (interrupt: () => boolean) => Promise<boolean>
  release: () => Promise<void>
  back: () => void
}

interface Lesson {
  version: number
  passes: number
  blocked?: boolean
  rule: DraftRule
  previous?: DraftRule
}

interface DraftLength {
  training_version?: number
  public_check?: DraftObservation
  option?: string
  transfer?: 'filled' | 'uncertain'
  title: string
  title_units: number
  body_units: number
}

interface Receipt {
  can_compare?: boolean
  drafts?: DraftLength[]
  state: Lesson | null
  seen: boolean
  review: string
  issued: number
}

interface Page {
  receipt: Receipt
  sample: DraftSample
  storesLimits: boolean
  canLocate: boolean
  generation: number
  version: number
}

function requireSamePage(prior: Page | undefined, generation: number, version: number, sample: DraftSample) {
  if (
    prior &&
    (prior.generation !== generation ||
      prior.version !== version ||
      JSON.stringify(prior.sample) !== JSON.stringify(sample))
  ) {
    throw Error('页面、账号或计划已变化，请重新识别')
  }
}

function description(rule: DraftRule, current: DraftSample) {
  const title = rule.title === 'semantic' ? '标题（标签识别）' : '标题（' + rule.title + '）'
  const bodyName = { plaintext: '纯文本编辑区', semantic: '标签识别', body: 'body', content: 'content' }
  const body = '正文（' + bodyName[rule.body] + '）'
  const path = rule.path_digest === current.rule.path_digest ? current.pathname : '其他已学路径'
  const address = rule.intent ? purposes[rule.intent] + ' · ' + path : rule.path

  return address + ' · ' + (rule.order === 'title-first' ? title + ' → ' + body : body + ' → ' + title)
}

type FieldAction = { option: string } | { approved: Preview } | { locate: DraftField }
type Action = 'inspect' | 'verify' | 'adopt' | 'forget' | 'restore' | 'compare' | FieldAction | EntryRequest
type Management = 'library' | Edit | HistoryRequest | PublicAction

function managesRules(action: Action | Management): action is Management {
  return action === 'library' || (typeof action === 'object' && ('row' in action || 'history' in action || 'publicPage' in action))
}

interface ReviewProps {
  page: Page
  busy: boolean
  run: (action: Action) => Promise<void>
}

interface Decision {
  note?: string
  action?: 'adopt' | 'verify'
  label?: string
}

function differences(saved: DraftRule, current: DraftRule) {
  const fields: [keyof DraftRule, string][] = [
    ['path', '新建路径'],
    ['path_digest', '新建路径'],
    ['intent', '页面用途'],
    ['order', '字段顺序'],
    ['title', '标题框'],
    ['body', '正文框'],
    ['field_digest', '字段名称或标签']
  ]

  return [...new Set(fields.filter(([key]) => saved[key] !== current[key]).map(([, name]) => name))]
}

function decision({ sample, receipt: { state, seen } }: Page): Decision {
  if (!state || state.blocked) {
    return { action: 'adopt', label: state ? '保存为新版本' : sample.rule.intent ? '确认学习这个新建页' : '确认字段示范' }
  }

  const changes = differences(state.rule, sample.rule)

  if (changes.length) {
    return { action: 'verify', label: '确认变化并冻结', note: changes.join('、') + '已变化。确认后将冻结原版本，重新示范前不能填写。' }
  }

  if (state.passes === 2) {
    return { note: '字段已验证，仅确认版式，未授予填写或发布权限。' }
  }

  if (seen) {
    return { note: '请重新打开空白编辑页，再识别并验证。同一页面只计一次。' }
  }

  return { action: 'verify', label: '验证当前空白页' }
}

interface DraftChoiceProps {
  item: DraftLength
  limits: DraftSample['limits']
  run: ReviewProps['run']
}

function DraftChoice({ item, limits, run }: DraftChoiceProps) {
  const { option } = item

  if (item.public_check) {
    return (
      <p>
        最近核对 · {new Date(item.public_check.observed_at).toLocaleString('zh-CN')} ·{' '}
        {observationText(item.public_check)}
      </p>
    )
  }

  if (item.transfer) {
    return (
      <p>
        {item.transfer === 'filled' ? '曾填入网页，请手动核对是否保存。' : uncertain}
        若已手动发布，请打开作品后点「接管并识别公开作品页」，也可在「学习搜索」中搜索并预览正文。
      </p>
    )
  }

  if (
    !option ||
    (limits.title >= 0 && item.title_units > limits.title) ||
    (limits.body >= 0 && item.body_units > limits.body)
  ) {
    return null
  }

  return (
    <Button onClick={() => void run({ option })} size="sm" variant="outline">
      预览并核对填写
    </Button>
  )
}

function LengthCheck({ page, busy, run }: ReviewProps) {
  const { drafts } = page.receipt
  const { limits } = page.sample

  return (
    <section aria-label="本地草稿长度">
      <Button disabled={busy} onClick={() => void run('compare')} size="sm" variant="outline">
        核对本地草稿长度
      </Button>
      <p>核对当前主题最近 10 篇中的公开稿件和主动选定的本站训练稿。只有单独确认填写后，网页才会收到所选稿件的标题和正文。</p>
      {drafts && (
        <div role="status">
          <p>本次核对按网页输入框声明的上限计算，部分表情占两位。网站还可能有其他限制。</p>
          {drafts.length === 0 && <p>没有可核对的公开草稿。</p>}
          <ol className="space-y-1">
            {drafts.map((item, index) => (
              <li className="break-words" key={index}>
                {item.training_version && <p className="text-xs">本站训练稿 · 第 {item.training_version} 版</p>}
                <strong>{item.title}</strong>
                <p>
                  标题 {fieldCount(item.title_units, limits.title)} · 正文 {fieldCount(item.body_units, limits.body)}
                </p>
                <DraftChoice item={item} limits={limits} run={run} />
              </li>
            ))}
          </ol>
        </div>
      )}
    </section>
  )
}

function DraftReview({ page, busy, run }: ReviewProps) {
  const [choice, setChoice] = useState<'restore' | 'forget'>()
  const state = page.receipt.state
  const { note, action, label } = decision(page)

  return (
    <div className="space-y-2">
      <p className="break-all">当前页 · {description(page.sample.rule, page.sample)}</p>
      {page.canLocate && (
        <div aria-label="核对字段位置" className="flex flex-wrap gap-2" role="group">
          <Button disabled={busy} onClick={() => void run({locate: 'title'})} size="sm" variant="outline">
            标出标题框
          </Button>
          <Button disabled={busy} onClick={() => void run({locate: 'body'})} size="sm" variant="outline">
            标出正文框
          </Button>
        </div>
      )}
      {page.sample.rule.field_digest && (
        <p className="text-xs text-muted-foreground">按占位提示和关联标签识别。请核对标题、正文和顺序。网站的原始字段名不会发送到后台。</p>
      )}
      {page.sample.rule.intent && (
        <p className="text-xs text-muted-foreground">
          请核对网址和新建用途。这里只保存路径摘要和用途，不保存页面标题或原始路径。请在同一地址另开两份空白页验证。
        </p>
      )}
      {state && (
        <p>
          版本 {state.version} · {description(state.rule, page.sample)} ·{' '}
          {state.blocked ? '已冻结' : '已验证 ' + state.passes + '/2 次'}
        </p>
      )}
      {page.storesLimits && action === 'verify' && !note && (
        <p className="text-xs text-muted-foreground">
          本页标题{fieldLimit(page.sample.limits.title)} · 正文{fieldLimit(page.sample.limits.body)}。两次一致的长度限制将用于本站试写。
        </p>
      )}
      {note && <p role="status">{note}</p>}
      {page.receipt.can_compare && <LengthCheck busy={busy} page={page} run={run} />}
      <div className="flex flex-wrap gap-2">
        {action && (
          <Button disabled={busy} onClick={() => void run(action)} size="sm">
            {label}
          </Button>
        )}
        {state?.previous && (
          <Button disabled={busy} onClick={() => setChoice('restore')} size="sm" variant="outline">
            回退字段规则
          </Button>
        )}
        {state && (
          <Button disabled={busy} onClick={() => setChoice('forget')} size="sm" variant="ghost">
            删除字段规则
          </Button>
        )}
      </div>
      {choice && (
        <ConfirmDialog
          confirmLabel={choice === 'restore' ? '恢复并重新验证' : '确认删除'}
          description={
            choice === 'restore' && state?.previous
              ? description(state.previous, page.sample) + '。恢复后需重新验证两次。'
              : '删除当前主题和网站账号的字段规则及上个版本，保留网站和本地稿件。'
          }
          dismissOnConfirm
          onClose={() => setChoice(undefined)}
          onConfirm={() => void run(choice)}
          open
          title={choice === 'restore' ? '回退草稿字段规则？' : '删除草稿字段规则？'}
        />
      )}
    </div>
  )
}

interface ApprovalProps {
  preview: Preview
  rule: DraftRule
  pathname: string
  close: () => void
  approve: () => void
}

// ConfirmDialog treats Enter/Space on any focused control as acceptance. External
// text transfer requires an explicit opt-in and a separate submit gesture.
export function DraftApproval({ preview, rule, pathname, close, approve }: ApprovalProps) {
  const [accepted, setAccepted] = useState(false)

  return (
    <Dialog
      onOpenChange={open => {
        if (!open) {
          close()
        }
      }}
      open
    >
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>仅向当前网页填写一次？</DialogTitle>
          <DialogDescription>
            网站可能立即自动保存或处理文字。只填写标题和正文，不上传图片，不点击发布。请留在当前窗口，等待页面重绘后核对结果。
          </DialogDescription>
        </DialogHeader>
        <p className="break-all">
          {preview.origin}
          {pathname} · 账号 {preview.account}
          {rule.intent && ' · ' + purposes[rule.intent]}
        </p>
        {preview.training_version && <p>本站训练稿 · 第 {preview.training_version} 版</p>}
        {rule.body === 'plaintext' && (
          <p className="text-sm">正文将填入空白纯文本编辑区，保留换行。请核对网页是否识别这些文字，正文长度上限未知。</p>
        )}
        <div className="max-h-[35vh] overflow-auto break-words rounded-md border p-3">
          <strong>{preview.title}</strong>
          <p className="whitespace-pre-wrap">{preview.body}</p>
        </div>
        <label className="flex items-start gap-2">
          <Checkbox checked={accepted} onCheckedChange={value => setAccepted(value === true)} />
          我已核对网站和账号，同意传送上述全文并接受网站可能自动保存
        </label>
        <DialogFooter>
          <Button onClick={close} type="button" variant="ghost">
            取消
          </Button>
          <Button
            disabled={!accepted}
            onClick={() => {
              if (accepted) {
                approve()
              }
            }}
            type="button"
          >
            填写一次
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

interface LessonAccess {
  generation: number
  draft_lesson?: number
  draft_plaintext?: boolean
  draft_semantic?: number
  draft_locate?: number
  draft_library?: number
  lesson_versions?: number
  draft_history?: number
  draft_public?: number
  draft_paths?: number
  draft_entries?: number
  draft_limits?: number
  draft_training?: number
}

function fieldEvidence(sample: DraftSample, lease: LessonAccess, action: Action, prior?: Page) {
  const { rule } = sample

  if (rule.field_digest && lease.draft_semantic !== 1) {
    throw Error('当前后台不支持按标签识别草稿，请更新后重新示范。')
  }

  if (rule.intent && lease.draft_paths !== 1) {
    throw Error('当前后台不支持学习新建路径，请更新后重新示范。')
  }

  if (rule.body === 'plaintext' && lease.draft_plaintext !== true) {
    throw Error('当前后台不支持纯文本编辑区，请更新后重新示范。')
  }

  return {
    generation: lease.generation,
    principal: sample.principal,
    sample: sample.sample,
    rule,
    ...(lease.draft_limits === 1 ? { field_limits: sample.limits } : {}),
    ...(lease.draft_training === 1 && (action === 'compare' || (typeof action === 'object' && !('locate' in action))) ? {include_training:true} : {}),
    ...(prior ? { review: prior.receipt.review, issued: prior.receipt.issued } : {})
  }
}

export function DraftLesson({ api, guest, site, worker, home, acquire, release, back }: Props) {
  const [preview, setPreview] = useState<Preview>()
  const [discovery, setDiscovery] = useState<Discovery>()
  const [library, setLibrary] = useState<DraftCatalog>()
  const [choice, setChoice] = useState<PublicChoice>()
  const [notice, setNotice] = useState('')
  const [marker] = useState(() => crypto.randomUUID())
  const filling = useRef(false)
  const [page, setPage] = useState<Page>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const sequence = useRef({ id: 0 })

  useEffect(() => {
    if (!discovery) {return}

    const timer = setTimeout(() => {
      setDiscovery(found => found === discovery ? undefined : found)
    }, discovery.expires - performance.now())

    return () => clearTimeout(timer)
  }, [discovery])

  useEffect(() => {
    if (!library) {return}

    const timer = setTimeout(() => {
      setLibrary(undefined)
      setNotice('确认已过期，请重新管理草稿规则。')
    }, (library.issued + 90) * 1000 - Date.now())

    return () => clearTimeout(timer)
  }, [library])

  useEffect(() => {
    if (!choice) {return}

    const timer = setTimeout(() => {
      setChoice(undefined)
      setNotice('确认已过期，请重新识别公开作品页。')
    }, choice.expires * 1000 - Date.now())

    return () => clearTimeout(timer)
  }, [choice])

  useEffect(() => {
    const lifecycle = sequence.current

    function clear() {
      lifecycle.id++
      setChoice(undefined)
      setPreview(undefined)
      setDiscovery(undefined)
      setLibrary(undefined)
      setNotice(filling.current ? uncertain : '')
      setPage(undefined)
      setBusy(false)
      setError('')
    }

    const types = ['did-start-navigation', 'did-navigate-in-page', 'render-process-gone']

    for (const event of types) {
      guest.addEventListener(event, clear)
    }

    return () => {
      lifecycle.id++

      for (const event of types) {
        guest.removeEventListener(event, clear)
      }
    }
  }, [guest])

  async function session(hold: boolean, check: () => void) {
    check()
    const version = (await api<{ version: number }>('/policy')).version
    check()

    if (hold && !(await acquire(() => false))) {
      throw Error('已有任务正在执行，请稍后再试')
    }

    check()
    const binding = { site, worker, version, local: true as const }
    const lease = await api<LessonAccess>('/worker/web-check', binding)
    check()

    if (lease.draft_lesson !== 1) {
      throw Error('请使用支持草稿教学的配套后台')
    }

    return { binding, lease }
  }

  async function handleField(context: TransferContext, action: FieldAction, prior: Page, lease: LessonAccess) {
    if ('locate' in action) {
      if (lease.draft_locate !== 1) {throw Error('当前后台不支持标出字段，请重新识别。')}

      await locateDraftField(context, action.locate, marker)
      context.check()
      setNotice('已标出' + (action.locate === 'title' ? '标题框' : '正文框') + '，边框将在 4 秒后消失。未填写文字。')
    } else if ('approved' in action) {
      filling.current = true
      await fillDraft(context, action.approved)
      context.check()
      setNotice('已核对两个输入框，页面重绘后标题和正文仍与预览一致。未点击提交，请手动检查网站是否保存。')
    } else {
      const next = await previewDraft(context, action.option)
      context.check()
      setPage(prior)
      setPreview({ ...next, training_version: prior.receipt.drafts?.find(draft => draft.option === action.option)?.training_version })
    }
  }

  async function handlePage(action: Action, origin: string, check: () => void) {
    const finding = typeof action === 'object' && 'discover' in action
    const { binding, lease } = await session(action === 'inspect' || (finding && !action.mark), check)
    const { version } = binding
    const { generation } = lease

    if (finding) {
      if (lease.draft_entries !== 1) {
        throw Error('当前后台不支持查找新建入口，请更新后再试。')
      }

      const found = await discoverEntries({ guest, api, home, check, binding, generation }, action)
      check()
      setDiscovery(found)

      return
    }

    const sample = await inspectDraft(guest, origin, site)
    check()
    const prior = action === 'inspect' ? undefined : page
    requireSamePage(prior, generation, version, sample)
    const payload = { ...binding, ...fieldEvidence(sample, lease, action, prior) }

    if (typeof action !== 'string' && prior) {
      await handleField({ api, guest, check, origin, site, sample, payload }, action, prior, lease)

      return
    }

    const receipt = await api<Receipt>('/worker/draft-lesson', { ...payload, action })
    check()
    setPage({ sample, generation, version, receipt, storesLimits: lease.draft_limits === 1, canLocate: lease.draft_locate === 1 })
  }

  async function handleManagement(action: Management, origin: string, check: () => void) {
    const start = action === 'library' || ('publicPage' in action && action.publicPage === true)
    const { binding, lease } = await session(start, check)
    const context = { api, guest, check, origin, binding: { ...binding, generation: lease.generation } }

    if (action !== 'library' && 'publicPage' in action) {
      const target = { ...context, supported: lease.draft_public === 1 }

      if (action.publicPage === true) {
        const review = await inspectPublicPage(target)
        check()
        setChoice(review)
      } else {
        const result = await comparePublicPage(target, action.publicPage)
        check()
        setNotice(result)
      }

      return
    }

    const result = await loadDraftCatalog({
      ...context,
      canManage: lease.draft_library === 1,
      canRestore: lease.lesson_versions === 1
    }, lease.draft_history === 1, action, library)

    check()
    setLibrary(result)

    if (action !== 'library' && 'row' in action) {
      setNotice(managementNotice(action, '草稿规则'))
    }
  }

  async function run(action: Action | Management) {
    const managing = managesRules(action)
    const finding = typeof action === 'object' && 'discover' in action

    if (busy || filling.current || (!managing && !finding && action !== 'inspect' && !page)) {
      return
    }

    const id = ++sequence.current.id
    setChoice(undefined)
    setPreview(undefined)
    setDiscovery(undefined)
    setLibrary(undefined)
    setNotice('')
    setBusy(true)
    setError('')

    if (typeof action !== 'object' || !('locate' in action)) {setPage(undefined)}

    try {
      const href = guest.getURL()
      const origin = new URL(home).origin

      const check = () => {
        current(guest, href)

        if (sequence.current.id !== id || guest.closest('[inert]') || window.document.hidden) {
          throw Error('当前页面已切换')
        }
      }

      if (managing) {
        await handleManagement(action, origin, check)
      } else {
        await handlePage(action, origin, check)
      }
    } catch (reason) {
      if (sequence.current.id === id) {
        setPage(undefined)
        setError(reason instanceof Error ? reason.message : '结果未确认，请重新识别')
      }
    } finally {
      filling.current = false

      if (sequence.current.id === id) {
        setBusy(false)
      }
    }
  }

  return (
    <section aria-label="草稿字段教学" className="space-y-2">
      {!library && (
        <p>请先检查登录。可在本站首页查找新建入口，或手动打开空白编辑页。若编辑页已改版或消失，可在本站普通页面管理草稿规则。</p>
      )}
      <p>请在 90 秒内确认，完成后点「结束接管」。查找、示范和管理都不会填写或提交稿件。</p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => void run({ discover: true })} size="sm" variant="outline">
          接管并查找新建入口
        </Button>
        <Button disabled={busy} onClick={() => void run('inspect')} size="sm">
          接管并识别空白草稿页
        </Button>
        <Button disabled={busy} onClick={() => void run('library')} size="sm" variant="outline">
          接管并管理草稿规则
        </Button>
        <Button disabled={busy} onClick={() => void run({ publicPage: true })} size="sm" variant="outline">
          接管并识别公开作品页
        </Button>
        <Button disabled={busy} onClick={back} size="sm" variant="ghost">
          返回网页助手
        </Button>
        <Button
          disabled={busy}
          onClick={() => {
            setChoice(undefined)
            setPage(undefined)
            setDiscovery(undefined)
            setLibrary(undefined)
            setBusy(true)
            void release()
              .then(back)
              .catch(() => setError('结束接管未确认，请核对当前窗口'))
              .finally(() => setBusy(false))
          }}
          size="sm"
          variant="outline"
        >
          结束接管
        </Button>
      </div>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {choice && <PublicDecision cancel={() => setChoice(undefined)} choice={choice} confirm={() => void run({ publicPage: choice })} />}
      {library && <LessonLibrary library={library} origin={new URL(home).origin} run={edit => void run(edit)} />}
      {library && <DraftHistory catalog={library} onRead={request => void run(request)} />}
      {discovery && <DraftEntries discovery={discovery} run={run} />}
      {preview && page && (
        <DraftApproval
          approve={() => void run({ approved: preview })}
          close={() => setPreview(undefined)}
          key={preview.ticket}
          pathname={page.sample.pathname}
          preview={preview}
          rule={page.sample.rule}
        />
      )}
      {page && <DraftReview busy={busy} key={page.receipt.review} page={page} run={run} />}
    </section>
  )
}
