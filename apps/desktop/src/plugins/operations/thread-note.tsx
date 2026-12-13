import { Button, type PluginContext, Textarea } from '@hermes/plugin-sdk'
import { useState } from 'react'

interface Note {
  text: string
  enabled: boolean
  revision: number
  epoch: number
}
export function ThreadNote({ ctx, id }: { ctx: PluginContext; id: string }) {
  const [note, setNote] = useState<Note>()
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  const send = async (update?: Note) => {
    setBusy(true)
    setMessage('')
    try {
      setNote(await ctx.rest<Note>('/operator/thread-note', { method: 'POST', body: { id, note: update } }))
      setMessage(update ? '已更新。后续生成的方案将使用新设置。' : '')
    } catch (e) {
      setMessage(String(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-2">
      <Button disabled={busy} variant="link" onClick={() => void send()}>
        {note ? '重新读取跟进记录' : '查看本次讨论的跟进记录'}
      </Button>
      {note && (
        <fieldset disabled={busy} className="space-y-2">
          <label>
            <input
              type="checkbox"
              checked={note.enabled}
              onChange={e => setNote({ ...note, enabled: e.target.checked })}
            />{' '}
            生成答复时参考本讨论的历史与备注
          </label>
          <Textarea
            aria-label="跟进备注"
            maxLength={300}
            value={note.text}
            onChange={e => setNote({ ...note, text: e.target.value })}
            placeholder="例如：核实周六露台安排后再答复"
          />
          <p className="text-muted-foreground">仅供当前讨论参考。删除备注不删除平台消息和办理回执。</p>
          <div className="flex gap-2">
            <Button onClick={() => void send(note)}>保存跟进设置</Button>
            <Button variant="outline" onClick={() => void send({ ...note, text: '', enabled: false })}>
              删除备注并关闭记忆
            </Button>
          </div>
        </fieldset>
      )}
      {message && <p role="status">{message}</p>}
    </div>
  )
}
