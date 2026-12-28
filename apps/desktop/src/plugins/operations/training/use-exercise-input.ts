import { useState } from 'react'

import { exerciseInput, type ExerciseInput } from './selection'
import type { Room } from './types'

export function useExerciseInput({ data, storage, journal }: Room) {
  const [form] = useState(() => data.selection ? exerciseInput(data) : undefined)

  const [input, setInput] = useState<ExerciseInput>(() => {
    if (data.selection) {
      return form?.previous ?? {mode:'自由试写', seed:data.proposal?.title ?? '', sources:data.selection.map(row => row.id)}
    }

    const mode = storage.get(journal + ':mode', '自由试写')

    return { mode, seed:storage.get(journal + ':seed:' + mode, ''), sources:[] }
  })

  function change(fields: Partial<ExerciseInput>) {
    const next = {...input,...fields}
    setInput(next)
    form?.save(next)
  }

  function selectMode(mode: string) {
    if (data.selection) {change({mode})}
    else {
      storage.set(journal + ':mode', mode)
      change({mode, seed: storage.get(journal + ':seed:' + mode, '')})
    }
  }

  function update(seed: string) {
    change({seed})

    if (!data.selection) {storage.set(journal + ':seed:' + input.mode, seed)}
  }

  function chooseTopic(seed: string, sources: string[]) {
    if (data.selection) {update(seed)}
    else {
      change({seed, sources})
      storage.set(journal + ':seed:' + input.mode, seed)
    }
  }

  return {...input, selectMode, update, chooseTopic, setSources: (sources: string[]) => change({sources}),
    clear: () => {
      if (form) {form.save()}
      else if (!data.selection) {storage.remove(journal + ':seed:' + input.mode)}
    }}
}
