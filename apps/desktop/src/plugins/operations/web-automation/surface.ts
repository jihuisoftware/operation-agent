import type { Guest } from '../types'

import { type Inspection, inspectSurface, type Surface } from './controls'

export const digest = async (value: unknown) => {
  const bytes = new TextEncoder().encode(JSON.stringify(value))
  const hash = await crypto.subtle.digest('SHA-256', bytes)

  return Array.from(new Uint8Array(hash), n => n.toString(16).padStart(2, '0')).join('')
}

export function inspect<T = Surface>(guest: Guest, input: Inspection): Promise<T> {
  return guest.executeJavaScript('(' + inspectSurface.toString() + ')(' + JSON.stringify(input) + ')')
}

export function current(guest: Guest, url: string) {
  if (!guest.isConnected || guest.getURL() !== url || guest.isLoadingMainFrame?.()) {
    throw Error('网页已变化，已停止后续操作')
  }
}
