import { Badge, Button, formatTimestampMinute } from '@hermes/plugin-sdk'
import { useState } from 'react'

import { Metrics, SourceCharts } from './analysis-charts'
import type { AnalysisApi, AnalysisReport } from './analysis-types'
import { DataDialog, ReportVersions } from './data-dialog'
import { IndustryFindings } from './industry-findings'

export function downloadAnalysis(content: string, name: string, mime: string) {
  const url = URL.createObjectURL(new Blob([content], { type: mime }))
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

interface AnalysisResultsProps {
  report: AnalysisReport
  view: string
  api: AnalysisApi
  onSource: (id: string) => void
}

export function AnalysisResults({ report, view, api, onSource }: AnalysisResultsProps) {
  const [error, setError] = useState('')
  const [savedFile, setSavedFile] = useState('')
  const [publicExport, setPublicExport] = useState(false)

  const exportReport = async (format: string) => {
    try {
      const result = await api<{ content: string; name: string; mime: string }>(
        `/reports/${report.id}/export?format=${format}&public=${publicExport}`
      )

      downloadAnalysis(result.content, result.name, result.mime)
    } catch (reason) {
      setError(String(reason))
    }
  }

  const findings = report.findings?.filter(item => item.view === view) || []
  const period = report.window

  return (
    <section className="space-y-5 [overflow-wrap:anywhere]">
      <header className="flex flex-wrap items-center gap-2">
        <div className="mr-auto space-y-1">
          <div className="flex flex-wrap items-center gap-2 font-medium">
            {period.start} 至 {period.end}
            {!report.current && <Badge variant="warn">历史报告 · 不用于自动写稿</Badge>}
          </div>
          <p className="text-xs text-muted-foreground">{formatTimestampMinute(report.created)} 生成</p>
        </div>
        <ReportVersions items={report.revisions} />
        <DataDialog label="报告信息" title="报告信息">
          <p>{report.detail}</p>
          {period.previous_start && (
            <p>
              对比日期 {period.previous_start} 至 {period.previous_end}
            </p>
          )}
          <p>AI 调用 {report.model_calls} 次</p>
        </DataDialog>
        <DataDialog icon="cloud-download" label="导出" title="导出报告">
          <div className="flex flex-wrap gap-2">
            <Button
              aria-pressed={!publicExport}
              onClick={() => setPublicExport(false)}
              variant={publicExport ? 'outline' : 'secondary'}
            >
              内部报告
            </Button>
            <Button
              aria-pressed={publicExport}
              onClick={() => setPublicExport(true)}
              variant={publicExport ? 'secondary' : 'outline'}
            >
              仅可公开内容
            </Button>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => void exportReport('markdown')}>导出 Markdown</Button>
            {report.sources && (
              <Button onClick={() => void exportReport('csv')} variant="outline">
                导出图表 CSV
              </Button>
            )}
            {publicExport && (
              <Button
                onClick={() =>
                  void api<{ path: string }>(`/reports/${report.id}/save-public-file`, {})
                    .then(r => setSavedFile(r.path))
                    .catch(reason => setError(String(reason)))
                }
                variant="outline"
              >
                保存到业务文件夹
              </Button>
            )}
          </div>
          {savedFile && <p role="status">{savedFile}</p>}
          {error && (
            <p className="text-destructive" role="alert">
              {error}
            </p>
          )}
        </DataDialog>
      </header>
      {(report.state === 'needs_attention' || report.state === 'failed') && <p>{report.detail}</p>}
      {report.sources && <SourceCharts sources={report.sources} />}
      <Metrics metrics={report.metrics} title="业务数据" />
      <Metrics metrics={report.operational_metrics} title="平台数据" />
      {report.findings && <IndustryFindings evidenceItems={report.evidence} findings={findings} onSource={onSource} />}
    </section>
  )
}
