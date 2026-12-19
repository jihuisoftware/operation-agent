/** Renderer contract. A ticket identifies a short-lived choice in a single window. */
export class UsbError extends Error {}

export interface UsbChoice {
  wireless?: boolean
  ticket: string
  name: string
  state: 'device' | 'unauthorized' | 'offline' | 'occupied'
}

export interface UsbPhone {
  ticket: string
  name: string
  apiLevel: number
}

export type UsbAction = 'wifi' | 'pair' | 'forget' | 'list' | 'open' | 'check' | 'frame' | 'close'

export interface UsbRequest {
  action: UsbAction
  profile: string
  connectionId: 'local'
  ticket?: string
  address?: string
  code?: string
}

export type UsbReply =
  | { kind: 'devices'; devices: UsbChoice[] }
  | { kind: 'connected'; phone: UsbPhone }
  | { kind: 'frame'; phone: UsbPhone; image: string; packageName: string }
  | { kind: 'closed' }
  | { kind: 'error'; message: string }

export interface AndroidUsbApi {
  onRevoked: (callback: (ticket: string) => void) => () => void
  invoke: (request: UsbRequest) => Promise<UsbReply>
}
