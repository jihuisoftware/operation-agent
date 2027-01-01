import type { CommentInbox } from '../comment-inbox'
import type { Api, Guest } from '../types'

export interface LessonProps {
  api: Api
  guest: Guest
  site: string
  worker: string
  home: string
  acquire: (interrupt: () => boolean) => Promise<boolean>
  release: () => Promise<void>
  back: () => void
  inbox?: CommentInbox
}

export async function openSession(
  { api, guest, site, worker, home, acquire, inbox }: LessonProps,
  hold: boolean,
  check: () => void
) {
  const origin = new URL(home).origin
  const { version } = await api<{ version: number }>('/policy')
  check()

  if (hold && !(await acquire(() => false))) {
    throw Error('已有任务正在执行，请稍后再试')
  }

  check()
  const binding = { version, site, worker, local: true as const }

  const lease = await api<{
    generation: number
    notification_lesson?: number
    notification_sections?: number
    notification_library?: number
    lesson_versions?: number
    notification_origin?: number
    notification_reply_check?: number
    notification_receipt?: number
  }>('/worker/web-check', binding)

  check()

  if (lease.notification_lesson !== 1) {
    throw Error('请使用支持评论教学的配套后台')
  }

  if (lease.notification_sections !== 1) {
    throw Error('当前后台不支持区分评论栏目，请更新后再识别。')
  }

  return {
    api,
    guest,
    origin,
    binding: { ...binding, generation: lease.generation },
    check,
    canManage: lease.notification_library === 1,
    canCheckReceipt: lease.notification_receipt === 1,
    canRestore: lease.lesson_versions === 1,
    refreshInbox: inbox?.received,
    canCheckReply: lease.notification_reply_check === 1,
    canLocateComment: lease.notification_origin === 1
  }
}
