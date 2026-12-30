import { Badge, Button } from '@hermes/plugin-sdk'
import { useRef, useState } from 'react'

import type { AnalysisReport, Finding } from './analysis-types'
import { DataDialog } from './data-dialog'
import { SourcePagination } from './source-pagination'

const PAGE_SIZE = 16

interface IndustryFindingsProps {
  findings: Finding[]
  evidenceItems: AnalysisReport['evidence']
  onSource: (id: string) => void
}

export function IndustryFindings({ findings, evidenceItems, onSource }: IndustryFindingsProps) {
  const [page, setPage] = useState(1)
  const list = useRef<HTMLDivElement>(null)
  const offset = (page - 1) * PAGE_SIZE
  const visible = findings.slice(offset, offset + PAGE_SIZE)

  function changePage(next: number) {
    setPage(next)
    list.current?.scrollIntoView({ block: 'start' })
  }

  return (
    <div className="space-y-5" ref={list}>
      {!findings.length && <p className="bg-muted/30 p-4">资料不足，暂时没有结论。</p>}
      {visible.map((finding, index) => (
        <article className="space-y-3 border-b pb-4" key={offset + index}>
          <div className="flex gap-2">
            <Badge>{finding.dimension}</Badge>
            <Badge>{finding.visibility === 'public' ? '可公开' : '内部参考'}</Badge>
          </div>
          <h3 className="font-medium">{finding.title}</h3>
          <p>{finding.text}</p>
          {(finding.scope || finding.counter || finding.unknowns || finding.evidence_ids.length > 0) && (
            <DataDialog label="查看依据" title={finding.title}>
              <div className="space-y-2 text-sm">
                {finding.scope && (
                  <p>
                    <span className="mr-3 text-muted-foreground">适用范围</span>
                    {finding.scope}
                  </p>
                )}
                {finding.counter && (
                  <p>
                    <span className="mr-3 text-muted-foreground">反向证据</span>
                    {finding.counter}
                  </p>
                )}
                {finding.unknowns && (
                  <p>
                    <span className="mr-3 text-muted-foreground">待核实</span>
                    {finding.unknowns}
                  </p>
                )}
              </div>
              <ul className="mt-4 space-y-5">
                {finding.evidence_ids.map(id => {
                  const evidence = evidenceItems.find(item => item.id === id)
                  const title = evidence?.title || evidence?.name || id
                  const summary = evidence?.summary || evidence?.definition

                  return (
                    <li className="space-y-2 text-sm" key={id}>
                      <p className="font-semibold">{title === evidence?.url ? '未命名来源' : title}</p>
                      {summary && <p>{summary}</p>}
                      {evidence?.value != null && <p>{evidence.value}</p>}
                      {evidence?.url && (
                        <Button onClick={() => onSource(id)} size="sm" variant="outline">
                          查看原始图文
                        </Button>
                      )}
                    </li>
                  )
                })}
              </ul>
            </DataDialog>
          )}
        </article>
      ))}
      {findings.length > PAGE_SIZE && (
        <SourcePagination
          key={page}
          label="分析结论分页"
          onPageChange={changePage}
          page={page}
          totalPages={Math.ceil(findings.length / PAGE_SIZE)}
        />
      )}
    </div>
  )
}
