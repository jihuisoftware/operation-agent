import { Button, host, type PluginContext } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'

import type { AnalysisApi, AnalysisCatalog } from './analysis-types'
import { BusinessImport, type Upload } from './business-import'
import { useMaterialRemoval } from './material-removal'
import { writingPath } from './writing/navigation'

interface FileRow {
  path: string
  name: string
  folder: boolean
  referenced: boolean
  manuscript: boolean
}
interface Status {
  folder: string | null
  pending_writes?: number
  problem?: string
  archived?: boolean
}
export function BusinessFiles({ ctx }: { ctx: PluginContext }) {
  const [parent, setParent] = useState('')
  const [rows, setRows] = useState<FileRow[]>([])
  const [status, setStatus] = useState<Status>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, setRevision] = useState(0)
  const [storedUploads, setStoredUploads] = useState<{ id: string; name: string }[]>()
  const [privateFile, setPrivateFile] = useState<{ upload: Upload; catalog: AnalysisCatalog }>()
  const [confirm, setConfirm] = useState('')
  const refresh = () => setRevision(n => n + 1)
  const removal = useMaterialRemoval({
    ctx,
    kind: 'file',
    rows: rows.filter(row => !row.folder).map(row => ({ id: row.path })),
    refresh,
    disabled: !!status?.archived || busy
  })
  const analysis: AnalysisApi = (path, body) => ctx.rest('/analysis' + path, { method: body ? 'POST' : 'GET', body })
  useEffect(() => {
    let active = true
    setRows([])
    setError('')

    const load = async () => {
      const next = await ctx.rest<Status>('/business-folder')

      if (!active) {
        return
      }
      setStatus(next)

      if (next.folder && !next.problem) {
        const result = await ctx.rest<FileRow[]>('/business-folder/files?parent=' + encodeURIComponent(parent))

        if (active) {
          setRows(result)
        }
      }
    }

    void load().catch(e => {
      if (active) {
        setError(String(e))
      }
    })

    return () => {
      active = false
    }
  }, [ctx, parent, revision])

  async function act(operation: () => Promise<void>) {
    setBusy(true)
    setError('')

    try {
      await operation()
      setConfirm('')
      refresh()
    } catch (reason) {
      setError(String(reason))
    } finally {
      setBusy(false)
    }
  }

  async function applyFileAction(row: FileRow, action: string) {
    const result = await ctx.rest<Upload & { draft?: string }>('/business-folder/files', {
      method: 'POST',
      body: { path: row.path, action }
    })

    if (action === 'private') {
      setPrivateFile({ upload: result, catalog: await analysis<AnalysisCatalog>('') })
    }

    if (result.draft) {
      host.navigate(writingPath('draft=' + encodeURIComponent(result.draft)))
    }
  }

  async function upload(file: File) {
    if (file.size > 20 * 1024 * 1024) {
      throw new Error('文件超过 20 MB')
    }

    const data = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result).split(',')[1])
      reader.onerror = () => reject(new Error('文件读取失败'))
      reader.readAsDataURL(file)
    })

    await ctx.rest('/business-folder/files', { method: 'POST', body: { action: 'upload', name: file.name, data } })
  }

  return (
    <section className="space-y-4 p-4">
      {status && !status.folder && <p>请到「业务与主题」为当前业务设置工作文件夹。</p>}
      {status?.problem && <p role="alert">{status.problem}</p>}
      {error && <p role="alert">{error}</p>}
      <Button disabled={busy} onClick={refresh} variant="outline">
        刷新业务文件
      </Button>
      {status?.folder && (
        <>
          <p className="select-text">
            {status.folder}
            {parent && '/' + parent}
          </p>
          {parent && (
            <Button onClick={() => setParent(parent.split('/').slice(0, -1).join('/'))} variant="link">
              上一级
            </Button>
          )}
          {!status.archived && !status.problem && (
            <label className="block">
              添加普通原件{' '}
              <input
                disabled={busy}
                onChange={e => {
                  const file = e.target.files?.[0]

                  if (file) {
                    void act(() => upload(file))
                  }
                  e.target.value = ''
                }}
                type="file"
              />
            </label>
          )}
          {removal.toolbar}
          <ul className="space-y-2">
            {rows.map(row => (
              <li key={row.path}>
                {row.folder ? (
                  <Button onClick={() => setParent(row.path)} variant="link">
                    {row.name} /
                  </Button>
                ) : (
                  <>
                    {row.name} · {row.name.includes('.') ? row.name.split('.').at(-1)?.toUpperCase() : '文件'} ·{' '}
                    {row.referenced ? '本主题已引用' : '未引用'}
                    {removal.control(row.path, row.name)}
                    {!status.archived && (
                      <FileAction
                        busy={busy}
                        confirm={confirm === row.path}
                        onConfirm={() => setConfirm(row.path)}
                        onUse={action => void act(() => applyFileAction(row, action))}
                        row={row}
                      />
                    )}
                  </>
                )}
              </li>
            ))}
          </ul>
          {!status.archived && (
            <Button
              onClick={() => void act(async () => setStoredUploads(await ctx.rest('/business-folder/private-uploads')))}
              variant="link"
            >
              查看系统保管的表格
            </Button>
          )}
          {storedUploads?.map(file => (
            <Button
              disabled={busy}
              key={file.id}
              onClick={() =>
                void act(async () =>
                  setPrivateFile({
                    upload: await ctx.rest('/business-folder/private-uploads/' + encodeURIComponent(file.id)),
                    catalog: await analysis('')
                  })
                )
              }
              variant="link"
            >
              继续导入 {file.name}
            </Button>
          ))}
          {privateFile && (
            <BusinessImport
              api={analysis}
              initialUpload={privateFile.upload}
              key={privateFile.upload.upload_id}
              saved={() => setPrivateFile(undefined)}
              templates={privateFile.catalog.templates}
            />
          )}
          {!!status.pending_writes && !status.archived && !status.problem && (
            <Button
              disabled={busy}
              onClick={() =>
                void act(async () => {
                  await ctx.rest('/business-folder/retry-writes', { method: 'POST' })
                })
              }
              variant="outline"
            >
              重试文件写入（{status.pending_writes}）
            </Button>
          )}
        </>
      )}
    </section>
  )
}

function FileAction({
  row,
  busy,
  confirm,
  onConfirm,
  onUse
}: {
  row: FileRow
  busy: boolean
  confirm: boolean
  onConfirm: () => void
  onUse: (action: string) => void
}) {
  if (row.manuscript) {
    return (
      <Button disabled={busy} onClick={() => onUse('revision')} variant="link">
        将外部修改导入待审核草稿
      </Button>
    )
  }

  if (/\.(csv|xlsx)$/i.test(row.name)) {
    return confirm ? (
      <>
        <span>工作目录中的原件可被聊天读取。确认后将文件保存在系统数据区并移除目录中的这份原件。</span>
        <Button disabled={busy} onClick={() => onUse('private')}>
          确认移入并设置数据权限
        </Button>
      </>
    ) : (
      <Button disabled={busy} onClick={onConfirm} variant="link">
        移入系统保管区
      </Button>
    )
  }

  if (/\.(png|jpe?g|webp)$/i.test(row.name)) {
    return (
      <Button disabled={busy} onClick={() => onUse('asset')} variant="link">
        确认图片使用授权并导入
      </Button>
    )
  }

  if (/\.(txt|md)$/i.test(row.name)) {
    return (
      <Button disabled={busy} onClick={() => onUse('source')} variant="link">
        引用到当前主题
      </Button>
    )
  }

  return (
    <Button disabled={busy || row.referenced} onClick={() => onUse('link')} variant="link">
      关联到当前主题
    </Button>
  )
}
