import { host, type PluginContext } from '@hermes/plugin-sdk'
import { atom } from 'nanostores'

import { $workspaces, type OperationScope, ownerKey, scopeKey, scopePath } from '../workspace-state'

import type { Catalog, TopicReference } from './types'

export interface PickedSource {
  id: string
  ticket: string
}

interface Selection {
  key: string
  items: PickedSource[]
  forms: Record<string, ExerciseInput>
  proposal?: TopicReference
}

export interface ExerciseInput {
  mode: string
  seed: string
  sources: string[]
}

// Keep work in this window, without copying source text or touching a saved exercise.
// An old link or a different Profile must not silently start an unrelated exercise.
const selections = atom<Record<string, Selection>>({})
export const expired = '试写选材已失效，请返回来源素材库重新选择。'

export function selectionContext() {
  const owner = host.state.requestOwner.get()
  const scope = $workspaces.get()[ownerKey(owner)]?.selected

  return scope && { scope, id: scopeKey(owner, scope) }
}

export function sameProposal(source: TopicReference, target?: TopicReference) {
  return target?.brief_id === source.brief_id && target.candidate_index === source.candidate_index &&
    target.review === source.review && target.card_revision === source.card_revision
}

export function openTraining(scope: OperationScope, picked: PickedSource[], proposal?: TopicReference) {
  const context = selectionContext()

  if (!context || context.scope.business_id !== scope.business_id || context.scope.topic_id !== scope.topic_id) {
    return false
  }

  const key = crypto.randomUUID()
  selections.set({ ...selections.get(), [context.id]: { key, forms: {}, proposal, items: picked.map(({id, ticket}) => ({id, ticket})) } })
  host.navigate(scopePath('/content?tab=training&materialSet=' + key, scope))

  return true
}

export async function loadSelection(ctx: PluginContext, key: string, platform: string) {
  const context = selectionContext()
  const handoff = context && selections.get()[context.id]

  if (!context || !handoff || handoff.key !== key) {
    throw Error(expired)
  }

  const path = scopePath('/writing-training/selection', context.scope)
  const proposal = handoff.proposal
  const result = await ctx.rest<Catalog>(path, {method:'POST', body:{platform, selection:handoff.items, ...(proposal && { proposal })}})

  if (context.id !== selectionContext()?.id || selections.get()[context.id] !== handoff ||
      result.platform !== platform || result.selection?.length !== handoff.items.length ||
      result.selection.some((row, index) => row.id !== handoff.items[index].id || !row.signature)) {
    throw Error(expired)
  }

  if (proposal ? !sameProposal(proposal, result.proposal?.reference) || !result.proposal?.title ||
    !!proposal.card_revision !== !!result.proposal.card : result.proposal) {
    throw Error('选题或试写依据已变化，请回到选题管理重新选择。')
  }

  return { ...result, materialSet: key }
}

export function exerciseInput(data: Catalog) {
  const context = selectionContext()
  const handoff = context && selections.get()[context.id]

  if (!context || !handoff || handoff.key !== data.materialSet) {return}
  const scope = JSON.stringify([data.platform, data.scope])

  return {
    previous: handoff.forms[scope],
    save(input?: ExerciseInput) {
      const live = selections.get()[context.id]

      if (live?.key !== handoff.key) {return}
      const forms = { ...live.forms }

      if (input) {forms[scope] = input}
      else {delete forms[scope]}

      selections.set({ ...selections.get(), [context.id]: {...live, forms} })
    }
  }
}

export function backToSources() {
  const scope = selectionContext()?.scope

  if (scope) {host.navigate(scopePath('/materials?tab=sources', scope))}
}

export function fromTopics(key: string) {
  const context = selectionContext()
  const entry = context && selections.get()[context.id]

  return entry?.key === key && !!entry.proposal
}

export function backToTopics() {
  const scope = selectionContext()?.scope

  if (scope) {host.navigate(scopePath('/content?tab=topics', scope))}
}
