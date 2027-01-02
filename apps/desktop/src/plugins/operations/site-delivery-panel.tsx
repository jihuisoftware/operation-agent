import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle
} from '@hermes/plugin-sdk'
import { useState } from 'react'

export interface SiteDelivery {
  state: 'cancelled' | 'queued' | 'checking' | 'unknown' | 'confirmed'
  reply: string
  check_expired?: boolean
  target_changed?: boolean
  transfer_reference?: string
  timeout?: 'pickup' | 'send' | 'check'
}

interface ApprovalProps {
  busy: boolean
  destination: string
  comment: string
  reply: string
  submit: () => void
}

export function SendSiteReply({ busy, destination, comment, reply, submit }: ApprovalProps) {
  const [open, setOpen] = useState(false)
  const [confirmed, setConfirmed] = useState(false)

  return (
    <>
      <Button
        disabled={busy}
        onClick={() => {
          setConfirmed(false)
          setOpen(true)
        }}
        size="sm"
      >
        批准网页回复
      </Button>
      <Dialog onOpenChange={setOpen} open={open}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>公开回复这条评论？</DialogTitle>
            <DialogDescription>
              助手将用下方账号在原评论下公开回复，占用一次回复额度。请先结束网页接管。
            </DialogDescription>
          </DialogHeader>
          <div className="max-h-72 space-y-2 overflow-auto break-words">
            <p className="font-medium">{destination}</p>
            <p className="whitespace-pre-wrap">原评论 · {comment}</p>
            <p className="whitespace-pre-wrap">将发送 · {reply}</p>
          </div>
          <label className="flex items-center gap-2">
            <Checkbox checked={confirmed} onCheckedChange={value => setConfirmed(value === true)} />
            已核对账号和原评论，确认尚未回复
          </label>
          <DialogFooter>
            <Button onClick={() => setOpen(false)} type="button" variant="ghost">
              取消
            </Button>
            <Button
              disabled={!confirmed || busy}
              onClick={() => {
                setOpen(false)
                submit()
              }}
              type="button"
            >
              确认发送一次
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

const labels = {
  cancelled: '原任务在网页领取前已取消，可退回草稿重新核对。',
  queued: '已批准，等待网页执行，请勿手动重复回复。',
  checking: '正在核对原评论，只读取结果。',
  unknown: '未能确认回复。请打开原通知，核对本人回复，不要重复发送。',
  confirmed: '已在原评论核实本人回复。'
}

function progress(delivery: SiteDelivery) {
  if (delivery.state === 'cancelled' && delivery.timeout === 'pickup') {
    return '等待网页领取超时，回复尚未发送。可退回草稿重新核对，原批准不会再次执行。'
  }

  if (delivery.state === 'unknown') {
    if (delivery.target_changed) {
      return '无法安全核对完整的原评论。请在原平台人工核对这条回复，勿重复发送。'
    }

    if (delivery.timeout === 'send') {
      return '网页已领取任务，但未按时返回结果。回复可能已发送，请只读核对，勿重复发送。'
    }

    if (delivery.timeout === 'check') {
      return '只读核对超时，原回复仍未确认。可重新核对，不会再次发送或扣除回复额度。'
    }

    if (delivery.check_expired) {
      return '核对期间账号或网页授权已变化，结果未采用。请确认原账号和原评论，再次只读核对，勿重复发送。'
    }
  }

  return labels[delivery.state]
}

export function DeliveryStatus({
  delivery,
  busy,
  verify
}: {
  delivery: SiteDelivery
  busy: boolean
  verify: () => void
}) {
  return (
    <section aria-label="网页回复进度" className="space-y-2">
      <p role="status">{progress(delivery)}</p>
      {delivery.transfer_reference && (
        <p className="text-xs text-muted-foreground">回复核对编号 {delivery.transfer_reference}</p>
      )}
      <p className="whitespace-pre-wrap break-words">{delivery.reply}</p>
      {delivery.state === 'cancelled' && (
        <Button disabled={busy} onClick={verify} size="sm" variant="outline">
          退回已复核草稿
        </Button>
      )}
      {delivery.state === 'unknown' && !delivery.target_changed && (
        <Button disabled={busy} onClick={verify} size="sm" variant="outline">
          只读核对本人回复
        </Button>
      )}
    </section>
  )
}
