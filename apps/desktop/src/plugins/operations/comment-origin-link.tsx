import { Button, host, useValue } from '@hermes/plugin-sdk'

import { commentInbox, type CommentTarget } from './comment-inbox'
import { $loginNavigation, $loginRequest } from './login-state'
import { $workspaces, ownerKey } from './workspace-state'

interface Props {
  site: string
  target: CommentTarget
  busy: boolean
}

export function CommentOriginLink({ site, target, busy }: Props) {
  const owner = useValue(host.state.requestOwner)
  const navigating = useValue($loginNavigation)
  const state = useValue($workspaces)[ownerKey(owner)]
  const business = state?.catalog?.businesses.find(b => b.id === state.selected?.business_id)
  const slot = state?.catalog?.accounts.find(a => a.id === business?.account)
  const page = slot?.manual_platforms?.find(p => p.id === site)

  if (!slot || !page) {
    return null
  }

  const loginOwner = { ...owner, account_id: slot.id }
  const inbox = commentInbox(loginOwner, site, page.url)

  if (!inbox) {
    return null
  }

  function open() {
    if (!page || !inbox || commentInbox(loginOwner, site, page.url)?.key !== inbox.key) {
      return
    }

    $loginRequest.set({
      id: crypto.randomUUID(),
      owner: loginOwner,
      platform: site,
      url: page.url,
      openOnly: true,
      showAssistant: true,
      commentScope: inbox.key,
      commentTarget: target
    })
  }

  return (
    <Button disabled={busy || !!navigating} onClick={open} size="sm" variant="outline">
      到网站核对原评论
    </Button>
  )
}
