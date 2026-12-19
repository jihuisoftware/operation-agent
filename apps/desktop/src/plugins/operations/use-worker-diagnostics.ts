import { host } from '@hermes/plugin-sdk'
import { useEffect, useMemo } from 'react'

import { bindLoginContext, recordWorkerState } from './login-diagnostics'
import type { LoginOwner } from './login-state'
import type { Guest } from './types'
import { ownerKey } from './workspace-state'

let rendererId: string | undefined

async function fingerprint(field: string, value?: string | null) {
  if (value == null) { return undefined }
  const input = new TextEncoder().encode(JSON.stringify([field, value]))
  const digest = await crypto.subtle.digest('SHA-256', input)

  return Array.from(new Uint8Array(digest).subarray(0, 6), byte => byte.toString(16).padStart(2, '0')).join('')
}

async function redactedIdentity(worker: string, owner: LoginOwner) {
  rendererId ??= crypto.randomUUID().replaceAll('-', '').slice(0, 12)

  const [worker_hash, account_hash, connection_hash, profile_hash] = await Promise.all([
    fingerprint('worker', worker), fingerprint('account', owner.account_id),
    fingerprint('connection', owner.connectionId), fingerprint('profile', owner.profile)
  ])

  return {
    renderer_id: rendererId, worker_hash, account_hash, connection_hash, profile_hash,
    connection: owner.connectionId == null ? 'unset' : owner.connectionId === 'local' ? 'local' : 'named',
    profile: owner.profile == null ? 'unset' : owner.profile === 'default' ? 'default' : 'named'
  }
}

export function useWorkerDiagnostics(guest: Guest, worker: string, owner: LoginOwner, primary: boolean) {
  const { profile, connectionId, account_id } = owner

  const context = useMemo(() => {
    const scope = { profile, connectionId, account_id }
    const key = ownerKey(scope)
    let identity: ReturnType<typeof redactedIdentity> | undefined

    return {
      active: () => ownerKey(host.state.requestOwner.get()) === key,
      identity: () => identity ??= redactedIdentity(worker, scope)
    }
  }, [worker, profile, connectionId, account_id])

  useEffect(() => bindLoginContext(guest, context), [guest, context])

  // Replacing a webview or opening another platform does not start a new polling worker.
  useEffect(() => {
    if (!primary || !window.hermesDesktop?.loginDiagnostics) { return }
    let active = context.active()
    recordWorkerState('WORKER_STARTED', context)

    const unsubscribe = host.state.requestOwner.listen(() => {
      const next = context.active()

      if (active === next) { return }
      active = next
      recordWorkerState('WORKER_ACTIVE_CHANGED', context)
    })

    return () => {
      unsubscribe()
      recordWorkerState('WORKER_STOPPED', context)
    }
  }, [context, primary])
}
