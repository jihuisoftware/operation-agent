import { host, type PluginContext, useValue } from '@hermes/plugin-sdk'

import { AccountCalendar } from './account-calendar'
import { AndroidUsb } from './android-usb'
import { AddPlatform, ManualPlatforms } from './manual-platform-controls'
import { weiboOrigin } from './manual-platforms'
import { PlatformLoginsPanel } from './platform-logins'
import { SearchCatalog } from './search-lesson-versions'
import { $workspaces, ownerKey } from './workspace-state'

export function AccountsPage({ ctx }: { ctx: PluginContext }) {
  const owner = useValue(host.state.requestOwner)
  const state = useValue($workspaces)[ownerKey(owner)]
  const account = state?.catalog?.businesses.find(b => b.id === state.selected?.business_id)?.account
  const loginOwner = { ...owner, account_id: account }
  const business = state?.selected?.business_id
  const slot = state?.catalog?.accounts.find(item => item.id === account)
  const saved = (slot?.manual_platforms ?? []).filter(page => !weiboOrigin(page))
  const pages = saved.filter(page => !page.needs_home_confirmation)
  const topic = state?.catalog?.topics.find(item => item.id === state.selected?.topic_id && !item.archived)
  const platformOwner = account && business ? { ...owner, account_id: account, business_id: business } : null

  return (
    <section aria-label="账号登录" className="h-full overflow-auto p-5 text-sm">
      <header className="mb-5 space-y-2">
        <div className="flex items-center justify-between gap-2">
          <h1 className="text-xl font-semibold">运营平台</h1>
          {platformOwner && (
            <div className="flex flex-wrap gap-2">
              {owner.connectionId === 'local' && owner.profile && window.hermesDesktop?.androidUsb &&
                state?.catalog?.current_business_id === platformOwner.business_id && (
                  <AndroidUsb account={platformOwner.account_id} api={window.hermesDesktop.androidUsb} ctx={ctx}
                    epoch={state.catalog?.run_epoch}
                    key={JSON.stringify([platformOwner, slot?.identity, state.selected?.topic_id, state.catalog.run_epoch,
                      pages.map(page => page.id)])}
                    pages={pages}
                    profile={owner.profile} scope={topic ? state.selected : undefined} />
                )}
              {state?.selected && topic && pages.length > 0 && state.catalog?.current_business_id === business &&
                <SearchCatalog ctx={ctx} key={JSON.stringify([platformOwner, topic.id, state.catalog?.run_epoch, pages.map(p => p.id)])}
                  owner={platformOwner} pages={pages} scope={state.selected} topic={topic.name} />}
              <AddPlatform ctx={ctx} key={JSON.stringify(platformOwner)} owner={platformOwner} pages={saved} />
            </div>
          )}
        </div>
        <p className="text-muted-foreground">登录后核对账号和支持的操作。完成验证后点击「结束接管」。</p>
      </header>
      <PlatformLoginsPanel ctx={ctx} key={JSON.stringify(loginOwner)} owner={loginOwner}>
        {platformOwner && (
          <ManualPlatforms ctx={ctx} key={JSON.stringify(platformOwner)} owner={platformOwner} pages={saved} />
        )}
      </PlatformLoginsPanel>
      <details className="mt-4">
        <summary className="cursor-pointer font-medium">账号发布时段与每日上限</summary>
        <AccountCalendar ctx={ctx} key={'calendar:' + JSON.stringify(loginOwner)} />
      </details>
    </section>
  )
}
