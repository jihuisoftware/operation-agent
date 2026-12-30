const kinds: Record<string, string> = {
  'notifications.read': '收件',
  'account.check': '检查账号',
  'account.revalidate': '复核账号',
  'publish.post': '发布',
  'reply.create': '回复',
  'comment.create': '评论',
  'comment.candidates': '评论候选',
  'account.follow': '关注',
  'content.collect': '采集',
  'publication.metrics': '作品数据',
  'action.verify': '核验',
  'site.editor.inspect': '只读检查发布页',
  'site.publish': '跨平台发布',
  'site.publication.verify': '核对公开作品',
  'site.reply': '发送已批准的网页回复',
  'site.verify': '核对网页回复',
  'message.apply': '处理通知',
  'message.verify': '核对通知',
  'direct_messages.read': '读取私信',
  'direct_messages.send': '发送私信'
}

const status: Record<string, string> = {
  partial: '只收到部分栏目',
  read: '网页已读回',
  entry: '已找到入口，尚未检查编辑区',
  ready: '已识别空白编辑区',
  done: '已结束',
  running: '执行中',
  failed: '未完成',
  blocked: '已阻止',
  unknown: '待核验',
  confirmed: '已确认',
  submitted: '已提交待核验',
  published: '已发布',
  logged_in: '已登录',
  logged_out: '未登录',
  cancelled: '已取消',
  verification: '需验证',
  measured: '已读取'
}

const editorResults: Record<string, string> = {
  occupied: '页面已有输入或素材，请先手动处理',
  length: '稿件超过页面长度上限',
  upload: '没有匹配的上传入口',
  login: '请先核实站内账号',
  unsupported: '请打开空白编辑区后再检查',
  expired: '检查已失效，请重新核对'
}

export interface WebReceipt {
  at: string
  intent: string
  state: string
  editor?: string
}

export function taskName(intent: string) {
  return kinds[intent] || '网页任务'
}

export function taskResult(receipt: WebReceipt) {
  if (
    ['unknown', 'submitted'].includes(receipt.state) &&
    [
      'site.publish',
      'site.reply',
      'site.verify',
      'site.publication.verify',
      'publish.post',
      'message.apply',
      'message.verify',
      'reply.create',
      'comment.create',
      'account.follow',
      'direct_messages.send'
    ].includes(receipt.intent)
  ) {
    return '待核对，勿重复提交'
  }

  if (receipt.editor && receipt.state !== 'cancelled' && editorResults[receipt.editor]) {
    return editorResults[receipt.editor]
  }

  return status[receipt.state] || '待核对'
}
