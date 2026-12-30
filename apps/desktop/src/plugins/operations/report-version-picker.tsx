import { Button, Codicon } from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { ReportSummary } from './analysis-types'
import { type Choice, ChoiceField } from './configuration-choices'
import { ReportDateCalendar } from './report-date-calendar'

const timeFormat = new Intl.DateTimeFormat('zh-CN', {
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hourCycle: 'h23'
})

interface ReportVersionPickerProps {
  reports: ReportSummary[]
  selectedId?: string
  loadedReport: ReportSummary | null
  onOpen: (id: string) => void
}

export function ReportVersionPicker({ reports, selectedId: openedId, loadedReport, onOpen }: ReportVersionPickerProps) {
  const [picked, onSelect] = useState<string>()

  // A report opened from a direct link may be older than the history catalog.
  const rows =
    loadedReport && loadedReport.id === openedId && !reports.some(row => row.id === openedId)
      ? [...reports, loadedReport]
      : reports

  const selected = rows.find(row => row.id === (picked ?? openedId)) ?? rows[0]

  if (!selected) {
    return <p className="rounded-lg bg-muted/30 p-5 text-muted-foreground">还没有历史报告</p>
  }

  const selectedId = selected.id
  const byDate = new Map<number | null, Choice[]>()
  let selectedDay: number | null | undefined

  for (const row of rows) {
    const date = new Date(row.created)
    const valid = Number.isFinite(date.getTime())
    const time = valid ? timeFormat.format(date) : '时间未知'
    const day = valid ? new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime() : null
    const versions = byDate.get(day) || []
    versions.push({ value: row.id, label: time })
    byDate.set(day, versions)

    if (row.id === selectedId) {selectedDay = day}
  }

  const versions = selectedDay === undefined ? [] : byDate.get(selectedDay) || []

  const timeOptions = versions.map((entry, index) =>
    versions.some((other, i) => i !== index && other.label === entry.label)
      ? { ...entry, label: `${entry.label}（版本 ${versions.length - index}）` }
      : entry
  )

  return (
    <section aria-label="查找报告" className="space-y-4 rounded-lg border border-(--ui-stroke-tertiary) p-4">
      <div className="grid items-end gap-3 @md:grid-cols-2 @2xl:grid-cols-[1fr_1fr_auto]">
        <ReportDateCalendar
          days={[...byDate.keys()]}
          onSelect={day => {
            const latest = byDate.get(day)?.[0]

            if (latest) {onSelect(latest.value)}
          }}
          selectedDay={selectedDay}
        />
        <ChoiceField
          allowCustom={false}
          allowEmpty={false}
          label="当日版本"
          onChange={onSelect}
          options={timeOptions}
          value={selectedId || ''}
        />
        <Button onClick={() => onOpen(selected.id)}>
          查看报告 <Codicon name="arrow-right" />
        </Button>
      </div>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
        {selected.window?.start && selected.window.end && (
          <span className="font-medium tabular-nums">
            {selected.window.start} 至 {selected.window.end}
          </span>
        )}
        {selected.detail && <p className="text-(--ui-text-secondary) [overflow-wrap:anywhere]">{selected.detail}</p>}
      </div>
    </section>
  )
}
