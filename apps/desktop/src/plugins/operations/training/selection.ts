import { host, type PluginContext } from '@hermes/plugin-sdk'
import { atom } from 'nanostores'

import { $workspaces, type OperationScope, ownerKey, scopeKey, scopePath } from '../workspace-state'

import type { Catalog } from './types'

export interface PickedSource {
  id: string
  ticket: string
}

interface Selection {
  key: string
  items: PickedSource[]
  forms: Record<string, ExerciseInput>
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

function current() {
  const owner = host.state.requestOwner.get()
  const scope = $workspaces.get()[ownerKey(owner)]?.selected

  return scope && { scope, id: scopeKey(owner, scope) }
}

export function openTraining(scope: OperationScope, picked: PickedSource[]) {
  const context = current()

  if (!context || context.scope.business_id !== scope.business_id || context.scope.topic_id !== scope.topic_id) {
    return false
  }

  const key = crypto.randomUUID()
  selections.set({ ...selections.get(), [context.id]: { key, forms: {}, items: picked.map(({id, ticket}) => ({id, ticket})) } })
  host.navigate(scopePath('/content?tab=training&materialSet=' + key, scope))

  return true
}

export async function loadSelection(ctx: PluginContext, key: string, platform: string) {
  const context = current()
  const handoff = context && selections.get()[context.id]

  if (!context || !handoff || handoff.key !== key) {
    throw Error(expired)
  }

  const path = scopePath('/writing-training/selection', context.scope)
  const result = await ctx.rest<Catalog>(path, {method:'POST', body:{platform, selection:handoff.items}})

  if (context.id !== current()?.id || selections.get()[context.id] !== handoff ||
      result.platform !== platform || result.selection?.length !== handoff.items.length ||
      result.selection.some((row, index) => row.id !== handoff.items[index].id || !row.signature)) {
    throw Error(expired)
  }

  return { ...result, materialSet: key }
}

export function exerciseInput(data: Catalog) {
  const context = current()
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
  const scope = current()?.scope

  if (scope) {host.navigate(scopePath('/materials?tab=sources', scope))}
}
