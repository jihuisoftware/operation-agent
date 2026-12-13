import { Button, host, type CronBlueprintOwner, type PluginContext, useValue } from '@hermes/plugin-sdk'
import { useRef, useState } from 'react'

import { $workspaces, ownerKey } from './workspace-state'

export function ManagerChat({ owner }: { ctx: PluginContext; owner: CronBlueprintOwner }) {
  const catalog = useValue($workspaces)[ownerKey(owner)]?.catalog
  const [selecting, setSelecting] = useState(false)
  const [selected, setSelected] = useState<string[]>([])
  const [error, setError] = useState('')
  const lock = useRef(false)
  const [busy, setBusy] = useState(false)
  const open = async () => {
    if (lock.current) return
    lock.current = true
    setBusy(true)
    setError('')
    try {
      const ids = selected
      const routes = await host.profileRoutes()
      const route = routes.find(
        r =>
          (owner.connectionId ? r.connectionId === owner.connectionId : r.primary) &&
          r.profile === (owner.profile || 'default')
      )
      if (!ids.length || !route) throw new Error('请选择业务并确认当前连接')
      const params = new URLSearchParams({ kind: 'management' })
      ids.forEach(id => params.append('business', id))
      if (ownerKey(host.state.requestOwner.get()) !== ownerKey(owner)) return
      await host.newChat(route, {
        firstMessage: {
          toolsets: ['operations', 'clarify'],
          requestId: crypto.randomUUID(),
          origin: {
            label: '运营管理对话',
            pluginId: 'operations',
            preparePath: '/assistant/prepare?' + params
          }
        }
      })
      setSelecting(false)
    } catch (reason) {
      setError(String(reason))
    } finally {
      lock.current = false
      setBusy(false)
    }
  }
  return (
    <div>
      <Button disabled={busy} onClick={() => setSelecting(!selecting)} variant="outline">
        运营管理对话
      </Button>
      {selecting && (
        <fieldset disabled={busy}>
          <legend>本次对话可管理的业务</legend>
          <Button onClick={() => setSelected(catalog?.businesses.map(b => b.id) || [])} variant="link">
            选择全部业务
          </Button>
          {catalog?.businesses.map(b => (
            <label className="mr-3" key={b.id}>
              <input
                checked={selected.includes(b.id)}
                onChange={e => setSelected(e.target.checked ? [...selected, b.id] : selected.filter(id => id !== b.id))}
                type="checkbox"
              />{' '}
              {b.name}
            </label>
          ))}
          <Button disabled={!selected.length} onClick={() => void open()}>
            打开管理对话
          </Button>
        </fieldset>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  )
}
