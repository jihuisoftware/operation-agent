import type { BlueprintCatalog } from './blueprint-types'
import { seedTemplateDefaults } from './business-config'
import type { SimpleMode } from './simple-start'
import type { Policy } from './types'

export type WorkMode = 'research' | 'peer' | 'content' | 'automatic' | 'custom'

const modes: Record<string, string[]> = {
  peer: ['peer_study', 'topics', 'content'],
  research: ['research', 'organize', 'analytics', 'industry', 'report'],
  content: ['research', 'organize', 'analytics', 'industry', 'topics', 'content', 'report'],
  automatic: [
    'research',
    'organize',
    'analytics',
    'industry',
    'topics',
    'content',
    'publish',
    'comments',
    'dm',
    'report'
  ]
}

export function workMode(policy: Policy): WorkMode {
  const selected = Object.keys(policy.modules)
    .filter(key => policy.modules[key])
    .sort()
    .join(',')

  return (Object.keys(modes).find(key => [...modes[key]].sort().join(',') === selected) as WorkMode) || 'custom'
}

export function selectMode(policy: Policy, mode: WorkMode): Policy {
  if (mode === 'custom') {
    return policy
  }

  return {
    ...policy,
    modules: Object.fromEntries(Object.keys(policy.modules).map(key => [key, modes[mode].includes(key)]))
  }
}

export function applyMode(policy: Policy, id: SimpleMode): Policy {
  const content = id === 'content'
  const automatic = id === 'automatic'
  const next = selectMode(policy, content ? 'content' : 'automatic')

  return {
    ...next,
    manual_confirmation: id === 'assisted',
    modules: { ...next.modules, comments: automatic },
    allowed: { ...policy.allowed, publish: !content, comment: automatic, reply: !content, dm: !content, follow: false },
    receive: { reply: !content, dm: !content, follow: false },
    receive_reactions: !content
  }
}

export function initialPlan(catalog: BlueprintCatalog): Policy {
  if (catalog.version > 0 || Object.values(catalog.policy.modules).some(Boolean)) {
    return structuredClone(catalog.policy)
  }

  return applyMode({ ...structuredClone(catalog.policy), image_mode: 'basic' }, 'content')
}

export function selectBusiness(policy: Policy, catalog: BlueprintCatalog, business: string): Policy {
  const template = catalog.templates.find(t => t.id === business)

  return template
    ? { ...seedTemplateDefaults(policy, template, catalog.version === 0), topic: policy.topic }
    : { ...policy, business_theme: business ? 'custom' : '', business_subtype: business }
}
