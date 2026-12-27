import { type CronBlueprintOwner, host, useValue } from '@hermes/plugin-sdk'
import { useEffect, useRef } from 'react'

import { loginPlatform } from './login-page'
import {
  $assistantRequest,
  $loginNavigation,
  $loginNavigationOwner,
  $loginRequest,
  $loginWorker,
  $loginWorkers,
  loginOwnerKey,
  type LoginRequest,
  sameLoginOwner
} from './login-state'
import { manualTarget } from './manual-site-session'
import { $operationsWorkerStatus, $showOperationsBrowser } from './state'
import { showAccount } from './workspace-state'

interface LoginMonitorProps {
  openManual?: (platform: string, openOnly?: boolean) => void
  openPage: (request: LoginRequest) => Promise<void>
  owner: CronBlueprintOwner
  worker: string
  takeOver: () => Promise<void>
  onStatus?: (status: string) => void
}

export function usePlatformLogin({
  openPage,
  openManual,
  owner,
  worker,
  takeOver,
  onStatus = $operationsWorkerStatus.set
}: LoginMonitorProps) {
  const request = useValue($loginRequest)
  const handledRequests = useRef(new Set<string>())
  useEffect(() => {
    $loginWorker.set({ owner, worker })
    $loginWorkers.set({ ...$loginWorkers.get(), [loginOwnerKey(owner)]: worker })

    return () => {
      if ($loginWorker.get()?.worker === worker) {
        $loginWorker.set(null)
      }

      const entries = { ...$loginWorkers.get() }

      if (entries[loginOwnerKey(owner)] === worker) {
        delete entries[loginOwnerKey(owner)]
        $loginWorkers.set(entries)
      }
    }
  }, [owner, worker])

  useEffect(() => {
    if (!request || !sameLoginOwner(request.owner, owner) || handledRequests.current.has(request.id)) {
      return
    }

    handledRequests.current.add(request.id)
    let disposed = false
    $loginNavigation.set(request.id)
    $loginNavigationOwner.set(owner)

    const open = async () => {
      try {
        const manual = request.platform.startsWith('manual-') && openManual

        const assistantScope = request.draftScope ?? request.commentScope

        if (assistantScope && (!manual || manualTarget(request.owner, request.platform, request.url)?.scope !== assistantScope)) {
          throw new Error('业务、主题或网站已变化，请回到原记录重新选择')
        }

        if (!manual && loginPlatform(request.url) !== request.platform) {
          throw new Error('平台登录地址不匹配')
        }

        if (manual && $showOperationsBrowser.get()) {
          host.revealPane('plugin-workspace:operations-browser')
        } else {
          $showOperationsBrowser.set(true)
        }

        const account = (owner as { account_id?: string }).account_id

        if (account) {
          showAccount(owner, account)
        }

        // Manual guests resolve the saved URL by ID and never control an automated guest.
        if (manual) {
          manual(request.platform,request.openOnly)

          if(request.showAssistant){$assistantRequest.set(request)}

          return
        }

        onStatus('正在暂停自动动作并打开登录页面…')
        await takeOver()

        if (disposed) {
          return
        }

        await openPage(request)

        if(!disposed&&request.showAssistant){$assistantRequest.set(request)}
      } catch (error) {
        if (!disposed) {
          onStatus(String(error))
          host.notify({ kind: 'error', message: `无法打开平台页面：${String(error)}` })
        }
      } finally {
        if ($loginNavigation.get() === request.id) {
          $loginNavigation.set(null)
          $loginNavigationOwner.set(null)
        }

        if ($loginRequest.get()?.id === request.id) {
          $loginRequest.set(null)
        }
      }
    }

    void open()

    return () => {
      disposed = true

      if ($loginNavigation.get() === request.id) {
        $loginNavigation.set(null)
        $loginNavigationOwner.set(null)
      }

      if ($loginRequest.get()?.id === request.id) {
        $loginRequest.set(null)
      }
    }
  }, [openPage, openManual, owner, request, takeOver, onStatus])
}
