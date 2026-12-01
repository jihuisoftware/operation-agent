import { Button, type CronBlueprintOwner, host, Input, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'

import { type OperationScope, ownerKey, scopePath, type WorkspaceBusiness } from './workspace-state'

interface Choice {
  path: string
  project?: { id: string; name: string }
}
interface Props {
  ctx: PluginContext
  owner: CronBlueprintOwner
}

export function FolderForm({
  ctx,
  owner,
  title,
  existingName,
  save
}: Props & {
  title: string
  existingName?: string
  save: (body: Record<string, string>) => Promise<void>
}) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState(existingName || '')
  const [custom, setCustom] = useState('')
  const [picked, setPicked] = useState(false)
  const [choice, setChoice] = useState<Choice>()
  const [connectionName, setConnectionName] = useState('')
  const [linked, setLinked] = useState(false)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const token = useRef('')
  const query = new URLSearchParams({ name: name.trim(), path: custom }).toString()
  useEffect(() => {
    let active = true
    setChoice(undefined)
    setLinked(false)

    if (open && name.trim()) {
      ctx
        .rest<Choice>('/workspaces/folder-choice?' + query, { owner })
        .then(value => {
          if (active) {
            setChoice(value)
            setError('')
          }
        })
        .catch(reason => {
          if (active) {setError(String(reason))}
        })
    }

    return () => {
      active = false
    }
  }, [ctx, owner, query, open, name])

  useEffect(() => {
    if (!open) {return}
    let active = true
    void host.connections().then(connections => {
      const connection = connections.find(item => owner.connectionId ? item.id === owner.connectionId : item.primary)

      if (active) {setConnectionName(connection?.label || '')}
    }).catch(() => { if (active) {setConnectionName('')} })

    return () => { active = false }
  }, [open, owner.connectionId])

  async function submit() {
    if (!choice || lock.current) {return}
    lock.current = true
    setBusy(true)
    setError('')

    try {
      await save({
        name: name.trim(),
        folder: choice.path,
        request_id: token.current,
        ...(picked ? { selected_existing: 'yes' } : {}),
        ...(linked && choice.project ? { project_id: choice.project.id } : {})
      })
      setOpen(false)
    } catch (reason) {
      setError(String(reason))
    } finally {
      lock.current = false
      setBusy(false)
    }
  }

  async function pick() {
    try {
      const selected = await host.pickProjectFolder()

      if (selected && ownerKey(host.state.requestOwner.get()) === ownerKey(owner)) {
        setChoice(undefined)
        setPicked(true)
        setCustom(selected)
      }
    } catch (reason) {
      setError(String(reason))
    }
  }

  if (!open)
    {return (
      <Button
        onClick={() => {
          token.current = crypto.randomUUID()
          setName(existingName || '')
          setCustom('')
          setPicked(false)
          setOpen(true)
        }}
        size="sm"
        variant="outline"
      >
        {title}
      </Button>
    )}

  return (
    <fieldset className="space-y-2" disabled={busy}>
      {!existingName && (
        <label>
          {title}名称
          <Input
            maxLength={120}
            onChange={e => {
              setChoice(undefined)
              setName(e.target.value)
            }}
            value={name}
          />
        </label>
      )}
      <p>
        工作文件夹 · {connectionName || owner.connectionId || '当前连接'} / {owner.profile || 'default'}
      </p>
      <Input
        aria-label="工作文件夹路径"
        onChange={e => {
          setChoice(undefined)
          setPicked(false)
          setCustom(e.target.value)
        }}
        placeholder="输入名称后显示建议目录"
        value={custom || choice?.path || ''}
      />
      <Button onClick={() => void pick()} size="sm" variant="outline">
        选择文件夹
      </Button>
      {choice?.project && (
        <label>
          <input checked={linked} onChange={e => setLinked(e.target.checked)} type="checkbox" />
          关联已有项目「{choice.project.name}」
        </label>
      )}
      <p className="text-xs text-muted-foreground">业务下的主题聊天可读取此目录内的普通文件。</p>
      <Button disabled={!choice || (!!choice.project && !linked)} onClick={() => void submit()} size="sm">
        确认{title}
      </Button>
      <Button onClick={() => setOpen(false)} size="sm" variant="ghost">
        取消
      </Button>
      {error && <p role="alert">{error}</p>}
    </fieldset>
  )
}

export function FolderControls({
  ctx,
  owner,
  business,
  scope,
  refresh
}: Props & {
  business: WorkspaceBusiness
  scope: OperationScope
  refresh: () => Promise<unknown>
}) {
  const [error, setError] = useState('')
  const files = () => host.navigate(scopePath('/materials?tab=files', scope))

  const openProject = async () => {
    try {
      if (business.project_id) {await host.openProject(business.project_id, owner)}
    } catch (reason) {
      setError(String(reason))
    }
  }

  const openFolder = async () => {
    try {
      const status = await ctx.rest<{ folder: string; problem?: string }>(scopePath('/business-folder', scope), {
        owner
      })

      if (status.problem) {throw new Error(status.problem)}
      const routes = await host.profileRoutes()

      if (ownerKey(owner) !== ownerKey(host.state.requestOwner.get())) {return}

      const route = routes.find(
        r =>
          (owner.connectionId ? r.connectionId === owner.connectionId : r.primary) &&
          r.profile === (owner.profile || 'default')
      )

      if (route?.mode === 'local' && status.folder && (await ctx.os.revealPath(status.folder))) {return}
      files()
    } catch (reason) {
      setError(String(reason))
    }
  }

  return (
    <div className="space-y-2">
      {business.folder && (
        <>
          <p className="select-text text-xs">{business.folder}</p>
          <Button onClick={() => void openFolder()} size="sm" variant="outline">
            打开工作文件夹
          </Button>
          <Button onClick={() => void openProject()} size="sm" variant="outline">
            打开关联项目
          </Button>
          <Button onClick={files} size="sm" variant="link">
            查看业务文件
          </Button>
        </>
      )}
      {!business.archived && (
        <FolderForm
          ctx={ctx}
          existingName={business.name}
          owner={owner}
          save={async body => {
            await ctx.rest(scopePath('/business-folder', scope), { method: 'POST', body, owner })
            await refresh()
          }}
          title={business.folder ? '重新定位文件夹' : '设置工作文件夹'}
        />
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  )
}
