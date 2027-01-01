import {
  Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
  host, type PluginContext, useValue
} from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import { openTraining, sameProposal, selectionContext } from './training/selection'
import { CardSummary, Excerpt } from './training/selection-preview'
import type { ExerciseCard, TopicReference, TrialSource } from './training/types'
import { $workspaces, type OperationScope, ownerKey, scopeKey } from './workspace-state'

interface Props {
  ctx: PluginContext
  reference: TopicReference
  title: string
  sources: string[]
  disabled: boolean
}

interface Item extends Omit<TrialSource, 'signature'> {
  ticket: string
}

interface Result extends OperationScope {
  card?: ExerciseCard
  reference: TopicReference
  title: string
  items: Item[]
}

const expired = '主题或候选已变化，请刷新选题后重新核对。'
const limit = 10

function validate(result: Result, request: Props, owner: string) {
  const current = selectionContext()
  const keys = [...new Set(request.sources)]

  if (!current || current.id !== owner || result.business_id !== current.scope.business_id ||
    result.topic_id !== current.scope.topic_id || !sameProposal(request.reference, result.reference) ||
    !!result.card !== !!request.reference.card_revision ||
    result.title !== request.title || !Array.isArray(result.items) || !result.items.length ||
    result.items.length !== keys.length || result.items.some((item, i) =>
      item.id !== keys[i] || !item.ticket || !item.excerpt)) {
    throw Error(expired)
  }
}

function Preview({ close, ...props }: Props & { close: () => void }) {
  const [request] = useState(props)
  const [result, setResult] = useState<Result>()
  const [checked, select] = useState<string[]>([])
  const [error, setError] = useState('')
  const [owner] = useState(() => selectionContext()?.id)
  const active = useValue(host.state.requestOwner)
  const selected = useValue($workspaces)[ownerKey(active)]?.selected
  const valid = !!selected && !!owner && owner === scopeKey(active, selected)

  useEffect(() => {
    if (!owner || !valid) {
      setResult(undefined)
      select([])

      return
    }

    let live = true

    void request.ctx.rest<Result>('/topics/training', { method: 'POST', body: request.reference }).then(page => {
      if (!live) {return}
      validate(page, request, owner)
      setResult(page)
      select(page.items.length <= limit ? page.items.map(item => item.id) : [])
    }).catch(() => {
      if (live) {setError('无法核对这组选题和原始资料。请刷新选题，若资料已更新或撤回，请重新策划或从素材库单独选材。')}
    })

    return () => { live = false }
  }, [request, owner, valid])

  function open() {
    if (!result || !valid || selectionContext()?.id !== owner) {
      setError(expired)

      return
    }

    const materials = result.items.filter(item => checked.includes(item.id))

    if (!materials.length || materials.length > limit || !openTraining(result, materials, request.reference)) {
      setError(expired)
    }
  }

  return <Dialog onOpenChange={next => { if (!next) {close()} }} open>
    <DialogContent bodyClassName="flex max-h-[85vh] flex-col" className="w-[94vw] max-w-2xl">
      <DialogHeader>
        <DialogTitle>核对选题依据</DialogTitle>
        <DialogDescription>
          只带入本次勾选的资料，题目可以在训练室修改。不改变正式选题、稿件或长期素材。点击「开始试写」后才会调用模型。
        </DialogDescription>
      </DialogHeader>
      {!valid || error ? <p role="alert">{valid ? error : expired}</p> : result ? <>
        <strong className="break-words">{result.title}</strong>
        {result.card && <CardSummary card={result.card} />}
        <p className="text-sm text-muted-foreground">
          {result.card ? '本篇引用与创作卡一起带入，不能替换。' : <>
          共 {result.items.length} 条 · 已勾选 {checked.length}/{limit} 条。展开可查看试写使用的原文，长文只带入前 1,600 字。
          </>}
        </p>
        <ul aria-label="选题引用资料" className="min-h-0 flex-1 space-y-3 overflow-y-auto text-sm">
          {result.items.map(item => {
            const used = checked.includes(item.id)

            return <li className="flex items-start gap-3" key={item.id}>
              <input aria-label={'试写使用 ' + item.title} checked={used} className="mt-1"
                disabled={!!result.card || (!used && checked.length >= limit)} onChange={() => select(used
                  ? checked.filter(key => key !== item.id) : [...checked, item.id])} type="checkbox" />
              <Excerpt item={item} />
            </li>
          })}
        </ul>
      </> : <p role="status">正在核对原始资料…</p>}
      <DialogFooter>
        <Button onClick={close} variant="ghost">取消</Button>
        <Button disabled={props.disabled || !valid || !!error || !checked.length} onClick={open}>带入训练室</Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
}

export function TopicTraining(props: Props) {
  const [open, show] = useState(false)

  return <>
    <Button disabled={props.disabled} onClick={() => show(true)} size="sm" variant="outline">查看依据并试写</Button>
    {open && <Preview {...props} close={() => show(false)} />}
  </>
}
