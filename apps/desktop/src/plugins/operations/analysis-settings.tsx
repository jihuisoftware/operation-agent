import {
  Button,
  Codicon,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
  Input
} from '@hermes/plugin-sdk'
import { useState } from 'react'

import type { AnalysisApi, AnalysisCatalog } from './analysis-types'
import { ChoiceField, choices } from './configuration-choices'
import { Problem } from './simple-problem'

const periods = [
  ['1', '今天'],
  ['7', '最近 7 天'],
  ['30', '最近 30 天'],
  ['custom', '自选日期']
]

interface Props {
  data: AnalysisCatalog
  api: AnalysisApi
  saved: () => void
}

export function AnalysisSettings({ data, api, saved }: Props) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [config, setConfig] = useState(data.settings.config)
  const [focus, setFocus] = useState('')
  const [error, setError] = useState('')
  const current = data.settings.config

  const period =
    current.period === 'custom'
      ? current.start + ' 至 ' + current.end
      : periods.find(([key]) => key === current.period)?.[1]

  const invalid = config.period === 'custom' && (!config.start || !config.end || config.start > config.end)

  const changeOpen = (value: boolean) => {
    if (busy) {
      return
    }

    if (value) {
      setConfig(current)
      setError('')
      setFocus('')
    }

    setOpen(value)
  }

  const save = async () => {
    setBusy(true)
    setError('')

    try {
      await api('/settings', { version: data.settings.version, config })
      setOpen(false)
      saved()
    } catch (e) {
      setError(String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2">
      <span className="font-semibold [overflow-wrap:anywhere]">{data.policy.topic || '未设置主题'}</span>
      <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
        <Codicon name="calendar" />
        {period}
      </span>
      <Dialog onOpenChange={changeOpen} open={open}>
        <DialogTrigger asChild>
          <Button size="sm" variant="outline">
            <Codicon name="settings-gear" />
            调整范围
          </Button>
        </DialogTrigger>
        <DialogContent
          bodyClassName="@container max-h-[86vh] overflow-auto space-y-5 p-5 text-sm"
          className="w-[94vw] max-w-xl"
        >
          <DialogHeader>
            <DialogTitle>调整分析范围</DialogTitle>
            <DialogDescription>保存后，下次分析时生效。</DialogDescription>
          </DialogHeader>
          <fieldset className="min-w-0 space-y-4" disabled={busy}>
            <div aria-label="分析周期" className="flex flex-wrap gap-1.5" role="group">
              {periods.map(([key, label]) => (
                <Button
                  aria-pressed={key === config.period}
                  key={key}
                  onClick={() => setConfig({ ...config, period: key })}
                  size="sm"
                  variant={key === config.period ? 'default' : 'outline'}
                >
                  {label}
                </Button>
              ))}
            </div>
            {config.period === 'custom' && (
              <div className="grid gap-3 @sm:grid-cols-2">
                <label className="grid gap-1">
                  开始日期
                  <Input
                    onChange={e => setConfig({ ...config, start: e.target.value })}
                    type="date"
                    value={config.start}
                  />
                </label>
                <label className="grid gap-1">
                  结束日期
                  <Input
                    min={config.start}
                    onChange={e => setConfig({ ...config, end: e.target.value })}
                    type="date"
                    value={config.end}
                  />
                </label>
                {invalid && <p className="col-span-full text-xs text-muted-foreground">请选择有效的起止日期</p>}
              </div>
            )}
            <div className="grid gap-3 @sm:grid-cols-2">
              <ChoiceField
                label="行业"
                onChange={industry => setConfig({ ...config, industry })}
                options={choices(['制造业', '零售电商', '本地生活', '内容与传媒', '专业服务', '教育培训'])}
                value={config.industry}
              />
              <ChoiceField
                label="地区（可选）"
                onChange={region => setConfig({ ...config, region })}
                options={choices(['中国', '华东', '华南', '华北', '海外'])}
                value={config.region}
              />
            </div>
            <div className="flex items-end gap-2">
              <div className="min-w-0 flex-1">
                <ChoiceField
                  label="关注的品牌或产品"
                  onChange={setFocus}
                  options={choices(data.policy.keywords)}
                  value={focus}
                />
              </div>
              <Button
                disabled={!focus.trim() || config.focus.includes(focus.trim()) || config.focus.length >= 30}
                onClick={() => {
                  setConfig({ ...config, focus: [...config.focus, focus.trim()] })
                  setFocus('')
                }}
                variant="outline"
              >
                添加
              </Button>
            </div>
            {!!config.focus.length && (
              <div className="flex flex-wrap gap-1">
                {config.focus.map(item => (
                  <Button
                    aria-label={'移除 ' + item}
                    key={item}
                    onClick={() => setConfig({ ...config, focus: config.focus.filter(v => v !== item) })}
                    size="sm"
                    variant="secondary"
                  >
                    {item} ×
                  </Button>
                ))}
              </div>
            )}
          </fieldset>
          {error && <Problem error={error} />}
          <div className="flex justify-end gap-2">
            <Button disabled={busy} onClick={() => changeOpen(false)} variant="outline">
              取消
            </Button>
            <Button disabled={busy || invalid} onClick={() => void save()}>
              {busy ? '保存中…' : '保存'}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  )
}
