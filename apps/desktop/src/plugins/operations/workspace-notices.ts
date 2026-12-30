import { type CronBlueprintOwner, host } from '@hermes/plugin-sdk'

import { carryoverPath, guardWorkspaceChange } from './workspace-navigation'
import { type OperationScope, ownerKey, scopePath } from './workspace-state'

export interface Reminder {
  id: string
  message: string
  scope: OperationScope
  report_id?: string | null
  destination?: 'distribution'
  carryover_day?: string
}

export function operatorDestination(reminder: Reminder) {
  if (reminder.destination === 'distribution') { return '/content?tab=distribution' }

  if (reminder.carryover_day && /^\d{4}-\d{2}-\d{2}$/.test(reminder.carryover_day)) {
    return carryoverPath(reminder.carryover_day)
  }

  return reminder.report_id ? '/overview?tab=reports&record=' + encodeURIComponent(reminder.report_id) : '/operator'
}

export function recordAction(owner: CronBlueprintOwner, scope: OperationScope | undefined, path: string) {
  if (!scope) { return undefined }

  return {
    label: '查看记录',
    onClick: () => {
      if (ownerKey(host.state.requestOwner.get()) !== ownerKey(owner)) {
        host.notify({ kind: 'info', message: `该记录属于 ${owner.profile || 'default'} Profile，请先切换到对应连接和 Profile。` })

        return
      }

      guardWorkspaceChange(owner, () => host.navigate(scopePath(path, scope)))
    }
  }
}
