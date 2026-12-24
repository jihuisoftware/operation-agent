import { choices } from './configuration-choices'

export const topicExamples = ['第一次买手冲豆怎么选', '小户型玄关的三种收纳方法', '如何看懂零件加工图纸']
export const goalChoices = choices([
  '积累可靠资料并形成每日简报', '持续产出有依据的内容', '解答常见问题并积累用户信任',
  '展示真实案例，获取匹配的业务咨询', '维护已有用户并复盘运营效果'
])
export const audienceChoices = choices(['入门读者', '行业从业者', '潜在客户', '本地消费者', '兴趣爱好者', '已关注用户'])
export const styleChoices = [
  ...choices(['真实、清楚、具体']),
  { label: '生活随手记', value: '像给朋友发消息，挑一个真实的小细节，几句话说完就停。' },
  ...choices(['专业务实', '轻松亲切', '简洁客观', '步骤教程', '故事叙述'])
]
export const timezoneChoices = [
  { value: 'Asia/Shanghai', label: '中国标准时间（上海）' },
  { value: 'Asia/Hong_Kong', label: '香港' }, { value: 'Asia/Singapore', label: '新加坡' },
  { value: 'Asia/Tokyo', label: '东京' }, { value: 'Europe/London', label: '伦敦' },
  { value: 'America/New_York', label: '纽约' }, { value: 'America/Los_Angeles', label: '洛杉矶' },
  { value: 'UTC', label: '世界协调时 UTC' }
]
export const priorityChoices = ['最高', '较高', '普通', '较低', '最低'].map((label, index) => ({ value: String(index + 1), label: `${index + 1} · ${label}` }))
