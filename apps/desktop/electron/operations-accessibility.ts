import type { WebContents } from 'electron'

interface AXNode {
  ignored?: boolean
  backendDOMNodeId?: number
  role?: { value?: string }
  name?: { value?: string }
}

const pending = new WeakSet<WebContents>()

/** No debugger port or generic CDP endpoint. Only resolve visible control names for this guest. */
export async function accessibleControls(host: WebContents, guest: WebContents | undefined, url: string) {
  if (
    !guest ||
    guest.isDestroyed() ||
    host.getType() !== 'window' ||
    guest.getType() !== 'webview' ||
    guest.hostWebContents !== host ||
    guest.getURL() !== url ||
    !url.startsWith('https://')
  ) {
    throw new Error('网页与当前窗口不匹配')
  }

  const client = guest.debugger

  if (client.isAttached() || pending.has(guest)) {
    return []
  }

  pending.add(guest)
  let attached = false

  try {
    client.attach('1.3')
    attached = true
    const { nodes } = (await client.sendCommand('Accessibility.getFullAXTree')) as { nodes: AXNode[] }

    const candidates = nodes
      .filter(
        n =>
          !n.ignored &&
          n.backendDOMNodeId &&
          ['link', 'tab', 'button', 'menuitem'].includes(n.role?.value || '') &&
          typeof n.name?.value === 'string' &&
          n.name.value.length > 0 &&
          n.name.value.length <= 32
      )
      .slice(0, 64)

    const result = await Promise.all(
      candidates.map(async n => {
        try {
          const { model } = await client.sendCommand('DOM.getBoxModel', { backendNodeId: n.backendDOMNodeId })
          const [x, y, , , right, bottom] = model.border

          return { x, y, w: right - x, h: bottom - y, name: n.name!.value! }
        } catch {
          return null
        } // Detached or display:none control.
      })
    )

    return !guest.isDestroyed() && guest.getURL() === url ? result.filter(r => r !== null) : []
  } finally {
    pending.delete(guest)

    if (attached && !guest.isDestroyed() && client.isAttached()) {
      client.detach()
    }
  }
}
