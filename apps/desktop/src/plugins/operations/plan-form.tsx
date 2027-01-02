import { Button, Checkbox, Codicon, host, Input } from '@hermes/plugin-sdk'
import { useRef, useState } from 'react'

import { AccountSelection } from './account-selection'
import { GoalFields, ListField, ModuleFields } from './blueprint-fields'
import { actionLabels, actionModules, type BlueprintCatalog } from './blueprint-types'
import { ChoiceField, KeywordChoices } from './configuration-choices'
import { goalChoices, topicExamples } from './configuration-presets'
import { selectBusiness, selectMode, workMode, type WorkMode } from './plan-config'
import { PlanSection } from './plan-section'
import { ScheduledInboxes } from './scheduled-inboxes'
import type { Policy } from './types'

interface Props {
  catalog: BlueprintCatalog
  policy: Policy
  change: (policy: Policy) => void
}

export function TopicField({ catalog, policy, change }: Props) {
  const topicInput = useRef<HTMLInputElement>(null)
  const [browsing, setBrowsing] = useState<string | null>(null)
  const industry = policy.business_theme === 'custom' ? policy.business_subtype || '' : policy.business_theme || ''
  const choice = browsing ?? industry
  const templates = catalog.templates.filter(template => template.kind === 'business')
  const examples = templates.find(template => template.id === choice)?.content_directions ?? topicExamples

  return (
    <div className="space-y-2">
      <label className="grid gap-2">
        你想做什么内容？
        <Input
          onChange={event => change({ ...policy, topic: event.target.value })}
          placeholder="例如：给第一次买手冲豆的人写一篇选豆指南"
          ref={topicInput}
          value={policy.topic}
        />
      </label>
      <details className="space-y-2">
        <summary className="cursor-pointer">从模板找灵感</summary>
        <ChoiceField
          label="行业模板"
          onChange={setBrowsing}
          options={templates.map(template => ({ value: template.id, label: template.title }))}
          value={choice}
        />
        <div aria-label="主题示例" className="flex flex-wrap gap-2" role="group">
          {examples.map(example => (
            <Button
              key={example}
              onClick={() => {
                change({ ...policy, topic: example })
                topicInput.current?.focus()
              }}
              size="sm"
              variant="outline"
            >
              {example}
            </Button>
          ))}
        </div>
        {choice !== industry && (
          <Button
            onClick={() => {
              change(selectBusiness(policy, catalog, choice))
              setBrowsing(null)
            }}
            size="sm"
            variant="link"
          >
            应用到当前业务
          </Button>
        )}
      </details>
      <details className="space-y-3">
        <summary className="cursor-pointer font-medium">读者、目标和写作风格</summary>
      <ChoiceField
        label="运营目标"
        onChange={goal => change({ ...policy, goal })}
        options={goalChoices}
        value={policy.goal}
      />
      <GoalFields onChange={change} policy={policy} />
      </details>
    </div>
  )
}

export function PlanForm({
  hideTopic,
  catalog,
  policy,
  change,
  navigate = host.navigate
}: Props & { hideTopic?:boolean; navigate?: (path: string) => void }) {
  return (
    <>
      {catalog.model_ready === false && (
        <div className="flex flex-wrap items-center gap-3 bg-muted/40 p-3">
          <Codicon name="plug" />
          <span>连接模型后才能生成分析与内容；现在可以先保存计划。</span>
          <Button onClick={() => navigate('/settings?tab=providers')} variant="outline">
            连接模型
          </Button>
        </div>
      )}
      {!hideTopic && <TopicField catalog={catalog} change={change} policy={policy} />}
      <PlanSection icon="folder-opened" title="内容来源">
        {(policy.modules.research || policy.modules.peer_study) && (
          <KeywordChoices onChange={keywords => change({ ...policy, keywords })} values={policy.keywords} />
        )}
        {policy.modules.research && (
          <>
            <ListField field="sources" label="网页地址" onChange={change} policy={policy} />
            <ListField field="rss_sources" label="RSS / Atom" onChange={change} policy={policy} />
          </>
        )}
        <Button onClick={() => navigate('/analysis')} variant="link">
          分析范围设置
        </Button>
        <Button onClick={() => navigate('/materials?tab=assets')} variant="link">
          管理授权素材
        </Button>
      </PlanSection>
    </>
  )
}

export function OperationFields({ policy, change, inboxes, inboxIssues }: Pick<Props, 'policy' | 'change'> & {
  inboxes?: BlueprintCatalog['inbox_options']
  inboxIssues?: BlueprintCatalog['inbox_issues']
}) {
  return (
    <>
      <div className="grid min-w-0 items-start gap-4 @lg:grid-cols-2">
        <ChoiceField
          allowCustom={false}
          allowEmpty={false}
          label="工作方式"
          onChange={value => change(selectMode(policy, value as WorkMode))}
          options={[
            { value: 'research', label: '研究分析' },
            ...('peer_study' in policy.modules ? [{ value: 'peer', label: '运营研究与写稿' }] : []),
            { value: 'content', label: '准备内容' },
            { value: 'automatic', label: '自动运营' },
            ...(workMode(policy) === 'custom' ? [{ value: 'custom', label: '自定义组合（保留当前设置）' }] : [])
          ]}
          value={workMode(policy)}
        />
        <ChoiceField
          allowCustom={false}
          allowEmpty={false}
          label="网页操作方式"
          onChange={value =>
            change({
              ...policy,
              publish_method: value as Policy['publish_method'],
              web_visual_fallback: false,
              web_visual_controls: false
            })
          }
          options={[
            { value: 'normal', label: '普通模式' },
            { value: 'hybrid', label: '混合模式' }
          ]}
          unsetLabel="保留旧版视觉发布，点此切换"
          value={policy.publish_method === 'computer_use' ? '' : (policy.publish_method ?? 'normal')}
        />
      </div>
      {policy.publish_method === 'computer_use' ? (
        <p className="text-sm text-muted-foreground" role="status">
          此计划仍使用旧版视觉发布，仅小红书发稿使用截图。选择并保存新方式后迁移。
        </p>
      ) : policy.publish_method === 'hybrid' ? (
        <div className="space-y-2 text-sm">
          <p className="text-muted-foreground">先用本地规则。遇到困难时，AI 可分析网页控件摘要，会消耗模型额度。</p>
          <label className="flex items-center gap-2">
            <Checkbox
              checked={policy.web_visual_controls === true}
              onCheckedChange={v => change({ ...policy, web_visual_controls: v === true })}
            />
            允许 AI 查看通知和评论入口截图（可能含账号和通知内容）
          </label>
          <label className="flex items-center gap-2">
            <Checkbox
              checked={policy.web_visual_fallback === true}
              onCheckedChange={v => change({ ...policy, web_visual_fallback: v === true })}
            />
            找不到发布入口时，允许 AI 查看小红书发布页截图
          </label>
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">仅使用本地脚本定位网页控件。</p>
      )}
      <label className="flex items-center gap-2">
        <Checkbox
          checked={Boolean(policy.manual_confirmation)}
          onCheckedChange={v => change({ ...policy, manual_confirmation: v === true })}
        />
        稿件与评论逐项人工确认
      </label>
      <PlanSection
        hint={Object.values(policy.modules).filter(Boolean).length + ' 项已选'}
        icon="checklist"
        title="任务与账号权限"
      >
        <ModuleFields onChange={change} policy={policy} />
        {['publish', 'comments', 'dm', 'follow'].some(name => policy.modules[name]) && (
          <AccountSelection onChange={change} policy={policy} />
        )}
        <label className="flex items-center gap-2">
          <Checkbox checked={!!policy.web_distribution} onCheckedChange={checked =>
            change({ ...policy, web_distribution: checked === true })} />
          允许跨平台分发，在作品页逐稿批准，共用每日发布额度
        </label>
        <ReceivePermissions change={change} policy={policy} />
        <ScheduledInboxes change={change} issues={inboxIssues} options={inboxes} policy={policy} />
        <div className="flex flex-wrap gap-4">
          {Object.entries(actionLabels)
            .filter(
              ([action]) =>
                !['source', 'publish', 'reply', 'dm', 'follow'].includes(action) &&
                policy.modules[action === 'comment' ? 'comments' : action]
            )
            .map(([action, label]) => (
              <label className="flex items-center gap-2" key={action}>
                <Checkbox
                  checked={policy.allowed[action]}
                  onCheckedChange={value =>
                    change({ ...policy, allowed: { ...policy.allowed, [action]: value === true } })
                  }
                />
                允许{label}
              </label>
            ))}
        </div>
        {policy.modules.dm && <ListField field="knowledge" label="已确认回复知识" onChange={change} policy={policy} />}
        {policy.modules.follow && (
          <ListField field="follow_terms" label="回关匹配条件" onChange={change} policy={policy} />
        )}
      </PlanSection>
    </>
  )
}

function ReceivePermissions({ policy, change }: Pick<Props, 'policy' | 'change'>) {
  const sources = {
    reply: policy.receive?.reply ?? policy.allowed.reply,
    dm: policy.receive?.dm ?? false,
    follow: policy.receive?.follow ?? policy.allowed.follow
  }

  const platforms: NonNullable<Policy['notification_platforms']> = policy.notification_platforms ?? ['xiaohongshu']

  const permissions = [
    {
      kind: 'reply' as const,
      receiveLabel: '接收评论/@通知',
      actionLabel: '允许审核后回复评论/@'
    },
    {
      kind: 'dm' as const,
      receiveLabel: '允许手动接收小红书私信',
      actionLabel: '允许逐条确认后发送已核实答复'
    },
    {
      kind: 'follow' as const,
      receiveLabel: '接收关注通知',
      actionLabel: '允许自动回关'
    }
  ]

  return (
    <div className="space-y-2">
      {(policy.modules.dm || policy.modules.follow) && (
        <fieldset className="flex flex-wrap gap-4">
          <legend>允许接收和处理通知的平台</legend>
          {(
            [
              ['xiaohongshu', '小红书'],
              ['zhihu', '知乎'],
              ['weibo', '微博']
            ] as const
          ).map(([id, label]) => (
            <label className="flex items-center gap-2" key={id}>
              <Checkbox
                checked={platforms.includes(id)}
                onCheckedChange={checked =>
                  change({
                    ...policy,
                    notification_platforms:
                      checked === true ? [...new Set([...platforms, id])] : platforms.filter(p => p !== id)
                  })
                }
              />
              {label}
            </label>
          ))}
          {policy.modules.dm && (
            <label className="flex items-center gap-2">
              <Checkbox
                checked={policy.receive_reactions ?? true}
                onCheckedChange={checked => change({ ...policy, receive_reactions: checked === true })}
              />
              接收赞和收藏
            </label>
          )}
          {platforms.includes('weibo') && (
            <p className="w-full text-xs text-muted-foreground">微博默认手动收件，定时接收需另行勾选。</p>
          )}
          <p className="w-full text-xs text-muted-foreground">关闭平台也会停止处理历史通知。小红书私信需单独授权。</p>
          <p className="w-full text-xs text-muted-foreground">其他平台可在「用户互动」手动收件，沿用下方设置。</p>
        </fieldset>
      )}
      {permissions
        .filter(({ kind }) => policy.modules[actionModules[kind]])
        .map(({ kind, receiveLabel, actionLabel }) => (
          <div className="flex flex-wrap gap-4" key={kind}>
            <label className="flex items-center gap-2">
              <Checkbox
                checked={sources[kind]}
                onCheckedChange={checked => {
                  const enabled = checked === true

                  change({
                    ...policy,
                    receive: {
                      ...sources,
                      [kind]: enabled
                    },
                    allowed: {
                      ...policy.allowed,
                      [kind]: enabled && kind !== 'dm' && policy.allowed[kind]
                    }
                  })
                }}
              />
              {receiveLabel}
            </label>

            <label className="flex items-center gap-2">
              <Checkbox
                checked={sources[kind] && policy.allowed[kind]}
                disabled={!sources[kind]}
                onCheckedChange={checked =>
                  change({
                    ...policy,
                    receive: sources,
                    allowed: {
                      ...policy.allowed,
                      [kind]: checked === true
                    }
                  })
                }
              />
              {actionLabel}
            </label>
          </div>
        ))}
    </div>
  )
}
