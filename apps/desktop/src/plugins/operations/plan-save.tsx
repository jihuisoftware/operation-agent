import { Button } from '@hermes/plugin-sdk'

import { actionLabels, type BlueprintPreview, moduleLabels } from './blueprint-types'
import { TOKENS_PER_MILLION } from './model-budget-fields'
import { inboxName } from './scheduled-inboxes'
import { replacesSavedValue } from './use-plan-editor'

const fields: Record<string, string> = {
  web_distribution: '允许跨平台分发',
  inbox_drafts: '自动拟回复草稿',
  scheduled_inboxes: '其他平台定时收件',
  receive: '收取消息',
  receive_reactions: '收取点赞等提醒',
  manual_confirmation: '逐项人工确认',
  topic: '内容方向',
  goal: '运营目标',
  audience: '目标受众',
  style: '内容风格',
  brand: '品牌',
  modules: '功能选择',
  publish_method: '网页操作方式',
  web_visual_fallback: '允许发布页截图辅助',
  web_visual_controls:'允许后台通知和评论截图辅助',
  allowed: '动作开关',
  limits: '每日额度',
  work_start: '运营开始时间',
  work_end: '运营结束时间',
  draft_goal: '每日新稿目标',
  inbox_interval: '收件间隔',
  timezone: '时区',
  sources: '网页来源',
  rss_sources: 'RSS',
  keywords: '关键词',
  knowledge: '回复知识',
  follow_terms: '回关条件',
  model_tokens: '每日模型预算',
  business_theme: '行业模板',
  business_subtype: '业务子类',
  account_id: '目标账号',
  deadline: '截止日期',
  priority: '优先级'
}

function inboxSelection(value: unknown) {
  const sites = Array.isArray(value) ? value : Object.keys((value ?? {}) as Record<string, string>)

  return sites.map(inboxName).join('、') || '全部关闭'
}

function formatChange(field: string, value: unknown) {
  if (field === 'scheduled_inboxes' || field === 'inbox_drafts') {
    return inboxSelection(value)
  }

  if (field === 'publish_method') {
    return value === 'hybrid' ? '混合模式' : value === 'computer_use' ? '旧版视觉发布' : '普通模式'
  }

  if (field === 'model_tokens') {
    if (value === null) {
      return '不限 Token'
    }

    if (typeof value === 'number') {
      return `${value / TOKENS_PER_MILLION} 百万 Token`
    }
  }

  if (typeof value === 'boolean') {return value ? '开' : '关'}

  if (typeof value === 'string') {return value || '未设置'}

  if (value && typeof value === 'object' && ['allowed', 'modules', 'receive'].includes(field)) {
    const labels =
      field === 'modules'
        ? moduleLabels
        : field === 'receive'
          ? { reply: '评论', dm: '私信', follow: '关注' }
          : actionLabels

    return (
      Object.entries(value)
        .filter(([, enabled]) => enabled)
        .map(([k]) => labels[k] || k)
        .join('、') || '全部关闭'
    )
  }

  return JSON.stringify(value, null, 2)
}

interface Props {
  enabled: boolean
  paused: boolean
  pending?: boolean
  canSaveSettings: boolean
  confirm: boolean
  preview: BlueprintPreview | null
  busy: boolean
  notice: string
  first: boolean
  save: (start: boolean) => Promise<void>
}

export function PlanSave({ enabled, paused, pending, canSaveSettings, confirm, preview, busy, notice, first, save }: Props) {
  const disabled = pending || busy || !preview || Boolean(preview.blocking?.length)

  return (
    <>
      {confirm && (
        <div className="space-y-2" role="status">
          <p>本次将更新以下已保存配置，请核对后再次保存：</p>
          {preview?.policy && (
            <p>
              {preview.policy.manual_confirmation ? '发稿和评论回复均需你确认。' : '按已保存的审核策略执行。'}
              {preview.policy.modules.publish ? '已选择发布。' : ''}
              {preview.policy.modules.comments ? '已选择主动评论。' : ''}
              {preview.policy.modules.dm ? '已选择互动，私信需逐条确认。' : ''}
            </p>
          )}
          {preview?.changes
            .filter(
              c =>
                replacesSavedValue(c) ||
                ['modules', 'allowed', 'receive', 'scheduled_inboxes', 'inbox_drafts', 'web_distribution', 'manual_confirmation', 'receive_reactions','web_visual_fallback','web_visual_controls','publish_method'].includes(c.field)
            )
            .map(c => (
              <details key={c.field}>
                <summary>{fields[c.field] || c.field}</summary>
                <pre className="whitespace-pre-wrap break-words text-xs">
                  {formatChange(c.field, c.before)} → {formatChange(c.field, c.after)}
                </pre>
              </details>
            ))}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {!enabled && !paused && <Button
          disabled={disabled || Boolean(notice)}
          onClick={() => void save(true)}
        >
          {busy ? '正在保存…' : first ? '开始运营' : '保存并启用每日运营'}
        </Button>}
        <Button disabled={disabled || !canSaveSettings} onClick={() => void save(false)} variant={enabled || paused ? 'default' : 'outline'}>
          {first ? '保存，稍后开始' : '保存设置'}
        </Button>
        {paused && <span className="text-xs text-muted-foreground">保存后仍然暂停，可在运营总览中恢复。</span>}
      </div>
    </>
  )
}
