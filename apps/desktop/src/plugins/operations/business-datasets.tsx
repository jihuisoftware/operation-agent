import { Badge, Button, Checkbox, type PluginContext } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { AnalysisApi, AnalysisCatalog, Dataset, Sharing, Template } from './analysis-types'
import { BusinessImport } from './business-import'
import { BusinessSharing } from './business-sharing'
import { DataDialog } from './data-dialog'
import { useMaterialRemoval } from './material-removal'

function DatasetPermissions({
  dataset,
  template,
  api,
  saved
}: {
  dataset: Dataset
  template: Template
  api: AnalysisApi
  saved: () => void
}) {
  const [sharing, setSharing] = useState<Sharing>(dataset.sharing)
  const [active, setActive] = useState(dataset.active)
  const [preview, setPreview] = useState<{ preview_token: string; model_sample: unknown[] } | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const update = async (save: boolean) => {
    setBusy(true)
    setError('')

    try {
      const body = { ...sharing, active, version: dataset.version }

      if (save && preview) {
        await api(`/datasets/${dataset.id}`, { ...body, preview_token: preview.preview_token })
        saved()
      } else {
        setPreview(await api(`/datasets/${dataset.id}/preview`, body))
      }
    } catch (reason) {
      setError(String(reason))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-4">
      <label className="flex items-center gap-2">
        <Checkbox
          checked={active}
          onCheckedChange={v => {
            setActive(v === true)
            setPreview(null)
          }}
        />
        纳入后续分析
      </label>
      <BusinessSharing
        onChange={value => {
          setSharing(value)
          setPreview(null)
        }}
        template={template}
        value={sharing}
      />
      {error && (
        <p className="text-destructive" role="alert">
          {error}
        </p>
      )}
      <Button disabled={busy} onClick={() => void update(false)} variant="outline">
        预览使用选项
      </Button>
      {preview && (
        <>
          <pre className="overflow-auto text-xs">{JSON.stringify(preview.model_sample, null, 2)}</pre>
          <Button disabled={busy} onClick={() => void update(true)}>
            确认并保存权限
          </Button>
        </>
      )}
    </div>
  )
}

export function BusinessDatasets({
  data,
  api,
  saved,
  ctx
}: {
  ctx: PluginContext
  data: AnalysisCatalog
  api: AnalysisApi
  saved: () => void
}) {
  const datasets = useMaterialRemoval({ ctx, kind: 'dataset', rows: data.datasets, refresh: saved })
  const batches = useMaterialRemoval({ ctx, kind: 'batch', rows: data.batches, refresh: saved })

  return (
    <div className="space-y-6">
      <BusinessImport api={api} saved={saved} templates={data.templates} />
      {!!data.datasets.length && <h3 className="font-medium">已导入的数据</h3>}
      {datasets.toolbar}

      {data.datasets.map(dataset => (
        <article className="space-y-3 border-t pt-4" key={`${dataset.id}:${dataset.version}`}>
          <h4 className="flex items-center gap-2 font-medium">
            {dataset.name}
            <Badge>{dataset.active ? '使用中' : '已停用'}</Badge>
            <Badge>{dataset.sharing.public_metrics.length ? '部分汇总可公开' : '仅内部'}</Badge>
            <span className="ml-auto">{datasets.control(dataset.id, dataset.name)}</span>
          </h4>
          <p className="text-xs text-muted-foreground">
            {dataset.scope_topic} · 版本 {dataset.version} · {dataset.batches.length} 个有效批次 ·{' '}
            {dataset.config.definition}
          </p>
          <div className="flex flex-wrap gap-2">
            <DataDialog label="使用权限" title={dataset.name + ' · 使用权限'}>
              {close => (
                <DatasetPermissions
                  api={api}
                  dataset={dataset}
                  saved={() => {
                    close()
                    saved()
                  }}
                  template={data.templates[dataset.config.template]}
                />
              )}
            </DataDialog>
            <DataDialog label="追加或替换" title={dataset.name + ' · 更新数据'}>
              {close => (
                <BusinessImport
                  api={api}
                  dataset={dataset}
                  saved={() => {
                    close()
                    saved()
                  }}
                  templates={data.templates}
                />
              )}
            </DataDialog>
          </div>
        </article>
      ))}
      {!!data.batches.length && (
        <DataDialog label="导入记录" title="导入记录与错误">
          {batches.toolbar}
          {data.batches.map(batch => (
            <div className="my-3 text-xs" key={batch.id}>
              <p>
                {batch.id} · 保存 {batch.inserted} · 重复 {batch.duplicates} · 无效 {batch.invalid}
                {batches.control(batch.id, batch.id)}
              </p>
              {batch.errors.map(e => (
                <p key={e.row}>
                  第 {e.row} 行：{e.error}
                </p>
              ))}
            </div>
          ))}
        </DataDialog>
      )}
    </div>
  )
}
