/** Renderer contract. A ticket identifies a short-lived choice in a single window. */
export class UsbError extends Error {}

export interface UsbChoice {
  wireless?: boolean
  ticket: string
  name: string
  state: 'device' | 'unauthorized' | 'offline' | 'occupied'
}

export interface UsbPhone {
  label?: string
  control?: 'held' | 'waiting' | 'unconfirmed' | 'occupied'
  pending?: string
  ticket: string
  name: string
  apiLevel: number
}

export interface PhoneAsset {
  business: string
  topic: string
  digest: string
  covers: boolean
}

export interface DraftChoice {
  id: string
  revision: string
  trial?: true
  reply?: true
  receipt?: true
}

export interface PhoneCopyView {
  label: string
  current: boolean
  channel: 'usb' | 'wifi'
  checked: number
  status: 'saved' | 'missing' | 'pending' | 'changed'
  issue?: 'partial' | 'incomplete' | 'changed'
}

export interface PhoneCleanup {
  at: number
  copies: number
  teaching: boolean
  pending: boolean
  held: boolean
}

export interface PhoneScope {
  business: string
  topic: string
  account: string
  epoch: number
}

export interface PhoneLesson {
  site: string
  operation: 'status' | 'bind' | 'sample' | 'begin' | 'finish' | 'discard' | 'recheck'
    | 'boardPhone' | 'boardWeb' | 'boardReceipt' | 'boardCancel'
  revision: number
}

export interface PhoneRecovery {
  site: string
  kind: 'card' | 'trial' | 'reservation'
  card: 'q0' | 'q1' | 'q2'
  login: 'alpha' | 'beta'
}

export interface PhoneLessonState {
  board?: {
    card: 'q0' | 'q1' | 'q2'
    state: 'ready' | 'pending' | 'saved'
    surface?: 'web' | 'phone'
    owner?: boolean
    can_cancel?: boolean
  }
  stage: 'none' | 'linked' | 'one' | 'candidate' | 'pending' | 'verified' | 'drift'
  revision: number
  origin: string
  packageName?: string
  version?: string
  login?: 'alpha' | 'beta'
  mode?: 'search' | 'title' | 'summary'
  queries?: string[]
}

export type CopyAction = 'export' | 'copies' | 'recheckCopy'
export type UsbAction = CopyAction | 'wifi' | 'pair' | 'forget' | 'list' | 'open' | 'check' | 'frame' | 'close' | 'verify' | 'pause' | 'resume' | 'lesson' | 'recoveries' | 'reference' | 'article' | 'metrics' | 'draft' | 'draftFeedback'

export interface UsbRequest {
  action: UsbAction
  profile: string
  connectionId: 'local'
  ticket?: string
  asset?: PhoneAsset
  draft?: DraftChoice
  scope?: PhoneScope
  lesson?: PhoneLesson
  site?: string
  sites?: string[]
  address?: string
  code?: string
}

export type UsbReply =
  | { kind: 'recoveries'; pending: PhoneRecovery[] }
  | { kind: 'reference'; message: string; feedback?: 'ready' | 'saved' }
  | { kind: 'lesson'; site: string; state: PhoneLessonState; message: string }
  | { kind: 'copies'; copies: PhoneCopyView[] }
  | {
      kind: 'transfer'
      phone: UsbPhone
      location: string
      status: 'saved' | 'reused' | 'missing' | 'cancelled' | 'writing' | NonNullable<PhoneCopyView['issue']>
    }
  | { kind: 'devices'; devices: UsbChoice[]; cleanup?: PhoneCleanup }
  | { kind: 'connected'; phone: UsbPhone }
  | { kind: 'frame'; phone: UsbPhone; image: string; packageName: string }
  | { kind: 'closed' }
  | { kind: 'error'; message: string; retryAfterMs?: number }

export interface AndroidUsbApi {
  onRevoked: (callback: (ticket: string) => void) => () => void
  invoke: (request: UsbRequest) => Promise<UsbReply>
}
