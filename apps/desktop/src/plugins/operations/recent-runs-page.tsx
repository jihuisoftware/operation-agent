import { Button, type PluginContext } from '@hermes/plugin-sdk'
import { useSearchParams } from 'react-router'

import { ExecutionQuality } from './execution-quality'
import { LibraryPage } from './library-page'
import { Empty } from './overview-ui'
import { RunReceipts } from './run-receipts'
import { RunRecord } from './run-record'

export function RecentRunsPage({ ctx }: { ctx: PluginContext }) {
  const [params, setParams] = useSearchParams()
  const record = params.get('record') || ''

  function showAll() {
    const next = new URLSearchParams(params)
    next.delete('record')
    setParams(next)
  }

  return (
    <section aria-label="最近执行">
      <ExecutionQuality ctx={ctx} />
      {record && <Button className="ml-4 mt-2" onClick={showAll} size="sm" variant="link">查看全部执行记录</Button>}
      <LibraryPage ctx={ctx} key={record} record={record} section="history">
        {({ runs, receipt_scope: scope }) => runs?.length ? runs.map(run => (
          <RunRecord expanded={run.id === record || undefined} key={run.id} run={run}>
            {scope && <RunReceipts ctx={ctx} key={JSON.stringify([scope.business_id, scope.topic_id, run.id])}
              run={run} scope={scope} />}
          </RunRecord>
        )) : <Empty icon="history">{record ? '当前主题没有这条执行记录' : '当前主题暂无执行记录'}</Empty>}
      </LibraryPage>
    </section>
  )
}
