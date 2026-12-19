/** Renderer contract. A ticket identifies a short-lived choice in a single window. */
export interface UsbChoice {
  ticket: string
  name: string
  state: 'device' | 'unauthorized' | 'offline' | 'occupied'
}

export interface UsbPhone {
  ticket: string
  name: string
  apiLevel: number
}

export type UsbAction = 'list' | 'open' | 'check' | 'frame' | 'close'

export interface UsbRequest {
  action: UsbAction
  profile: string
  connectionId: 'local'
  ticket?: string
}

export type UsbReply =
  | { kind: 'devices'; devices: UsbChoice[] }
  | { kind: 'connected'; phone: UsbPhone }
  | { kind: 'frame'; phone: UsbPhone; image: string; packageName: string }
  | { kind: 'closed' }
  | { kind: 'error'; message: string }

export interface AndroidUsbApi {
  invoke: (request: UsbRequest) => Promise<UsbReply>
}
