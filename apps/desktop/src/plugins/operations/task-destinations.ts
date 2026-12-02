export const destinations = {
  verify_model: ['去今日任务验证', '/cron?tab=today'],
  files: ['查看待写文件', '/materials?tab=files'],
  folder: ['重新定位文件夹', '/operations/workspaces?focus=folder'],
  providers: ['检查模型配置', '/settings?tab=providers'],
  task_detail: ['查看任务详情', '/cron?tab=history&historyView=operations.ledger'],
  topic_status: ['查看主题运行状态', '/overview?section=workspace-summary'],
  business: ['管理当前业务', '/operations/workspaces'],
  deadline: ['调整截止日期', '/operations/workspaces?view=plan&planTab=operations'],
  topics: ['去选题', '/content?tab=topics'],
  login: ['去登录', '/accounts'],
  account: ['查看账号', '/accounts'],
  assets: ['查看素材', '/materials?tab=assets'],
  sources: ['查看来源', '/materials?tab=sources'],
  plan: ['查看运营计划', '/operations/workspaces?view=plan'],
  budget: ['查看模型额度', '/token-usage']
} as const
