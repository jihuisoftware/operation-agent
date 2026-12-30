import { Checkbox, Input, Textarea } from '@hermes/plugin-sdk'

import { actionLabels, actionModules, moduleLabels } from './blueprint-types'
import { ChoiceField, choices } from './configuration-choices'
import { audienceChoices, priorityChoices, styleChoices, timezoneChoices } from './configuration-presets'
import { SourceLimitField } from './source-limit-field'
import type { Policy } from './types'

export interface PolicyFieldsProps {
  policy: Policy
  onChange: (policy: Policy) => void
}

export function GoalFields({ policy, onChange }: PolicyFieldsProps) {
  return (
    <div className="grid min-w-0 items-start gap-4 @xl:grid-cols-2">
      <label className="grid gap-2">
        项目／品牌
        <Input onChange={event => onChange({ ...policy, brand: event.target.value })} value={policy.brand} />
      </label>
      <ChoiceField
        label="目标受众"
        onChange={audience => onChange({ ...policy, audience })}
        options={audienceChoices}
        value={policy.audience}
      />
      <ChoiceField
        label="内容风格"
        onChange={style => onChange({ ...policy, style })}
        options={styleChoices}
        value={policy.style}
      />
      <label className="grid min-w-0 gap-2">自动配图方式
        <select className="min-w-0 rounded border bg-background p-2 text-xs" onChange={event => onChange({ ...policy, image_mode: event.target.value as Policy['image_mode'] })} value={policy.image_mode === 'basic' ? 'basic' : policy.image_mode || 'magazine'}>
          <option value="magazine">杂志组图（3–6 页，最多 2 张 AI 主图）</option>
          <option value="designer">单张封面（自动设计）</option>
          <option value="basic">单张封面（本地模板）</option>
        </select>
        <span className="text-xs text-muted-foreground">没有生图模型时，使用本地封面模板。</span>
      </label>
    </div>
  )
}

export function ModuleFields({ policy, onChange }: PolicyFieldsProps) {
  return (
    <div className="space-y-2">
      <h3 className="font-medium">选择要做的事</h3>
      <p className="text-xs text-muted-foreground">
        信息采集搜索公开网页和订阅。运营研究只看小红书同类作品，两项可单独开启。
      </p>
      <div className="grid gap-3 @md:grid-cols-2 @2xl:grid-cols-3">
        {Object.entries(moduleLabels).filter(([key]) => key !== 'peer_study' || key in policy.modules).map(([module, label]) => (
          <label className="flex items-center gap-2" key={module}>
            <Checkbox
              checked={policy.modules[module]}
              onCheckedChange={value =>
                onChange({ ...policy, modules: { ...policy.modules, [module]: value === true } })
              }
            />
            {label}
          </label>
        ))}
      </div>
      {policy.modules.peer_study && (
        <p className="text-sm text-muted-foreground">
          请在运营窗口登录小红书。每天按主题搜索一次，优先读点赞较多的作品，每轮最多 3 篇，与采集共用每日读取额度。AI 分析标题、开头和选题角度，结果见「运营资料 → 运营研究」。
          {!policy.modules.research && '无需开启资料整理。选题和写稿只使用当天的研究样本。'}
        </p>
      )}
    </div>
  )
}

export function ListField({ label, field, policy, onChange }: PolicyFieldsProps & {
  label: string
  field: 'sources' | 'rss_sources' | 'knowledge' | 'follow_terms'
}) {
  return (
    <label className="grid gap-2">
      {label}（每行一条）
      <Textarea
        onBlur={() => onChange({ ...policy, [field]: policy[field].map(s => s.trim()).filter(Boolean) })}
        onChange={e => onChange({ ...policy, [field]: e.target.value.split('\n') })}
        rows={3}
        value={policy[field].join('\n')}
      />
    </label>
  )
}

export function ScheduleFields({ policy, onChange,hideWindow }: PolicyFieldsProps & {hideWindow?:boolean}) {
  const update = (key: keyof Policy, value: number | string) => onChange({ ...policy, [key]: value })

  return (
    <div className="space-y-4">
      {!hideWindow && <DailyWindowFields onChange={onChange} policy={policy} />}
      <ChoiceField
        allowEmpty={false}
        label="时区"
        onChange={value => update('timezone', value)}
        options={timezoneChoices}
        value={policy.timezone}
      />
      <div className="grid gap-4 @md:grid-cols-2">
        <label className="grid gap-2">
          截止日期（可选）
          <Input
            onChange={event => update('deadline', event.target.value)}
            type="date"
            value={policy.deadline.slice(0, 10)}
          />
          <span className="text-xs text-muted-foreground">不选日期表示长期运营</span>
        </label>
        <ChoiceField
          allowCustom={false}
          allowEmpty={false}
          label="目标优先级"
          onChange={value => update('priority', Number(value))}
          options={priorityChoices}
          value={String(policy.priority)}
        />
      </div>
    </div>
  )
}

export function BudgetFields({ policy, onChange }: PolicyFieldsProps) {
  const setLimit = (action: string, value: number) => onChange({ ...policy, limits: { ...policy.limits, [action]: value } })

  return (
    <div className="space-y-4">
      <div className="grid gap-2">
        <label>本主题每日自动生图上限（张）<input max={100} min={0} onChange={event => onChange({ ...policy, designer_daily_limit: Number(event.target.value) })} type="number"
          value={policy.designer_daily_limit ?? 1} /></label>
        <p className="text-xs text-muted-foreground">重用底图和本地排版不占生图张数。</p>
      </div>
      {Object.entries(policy.limits)
        .filter(([a]) => (a === 'source' ? policy.modules.research || policy.modules.peer_study : policy.modules[actionModules[a]]))
        .map(([action, value]) => action === 'source' ? (
          <SourceLimitField key={action} minimum={5} onChange={next => setLimit('source', next)} value={value} />
        ) : (
          <ChoiceField
            key={action}
            label={`${actionLabels[action]}每日上限`}
            max={1000}
            onChange={next => setLimit(action, Number(next))}
            options={choices(
              [0, 1, 3, 5, 10, 20, 50, 100, 1000].map(String)
            )}
            type="number"
            value={String(value)}
          />
        ))}
    </div>
  )
}

export function DailyWindowFields({ policy, onChange, compact }: PolicyFieldsProps & { compact?: boolean }) {
  const update = (key: keyof Policy, value: number | string) => onChange({...policy,[key]:value})

  const inbox = !compact || policy.modules.dm || policy.modules.follow

  return <div className={'grid gap-3 @md:grid-cols-2 ' + (inbox ? '@3xl:grid-cols-4' : '@xl:grid-cols-3')}>
            <label>运营开始时间<Input onChange={e => update('work_start', e.target.value)} type="time" value={policy.work_start ?? ''} /></label>
            <label>运营结束时间<Input onChange={e => update('work_end', e.target.value)} type="time" value={policy.work_end ?? ''} /></label>
            <label>每日新稿目标（篇）<Input max={100} min={1} onChange={e => update('draft_goal', Number(e.target.value))} type="number" value={policy.draft_goal ?? ''} /></label>
            {inbox && <label>收件间隔（分钟）<Input max={1440} min={1} onChange={e => update('inbox_interval', Number(e.target.value))} type="number" value={policy.inbox_interval ?? ''} /></label>}
          </div>
}
