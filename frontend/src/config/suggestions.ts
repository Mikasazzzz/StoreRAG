export interface SuggestedQuestion {
  id: string
  category: string
  question: string
  hint: string
  icon: 'receipt' | 'coffee' | 'graduation'
}

export const SUGGESTED_QUESTIONS: SuggestedQuestion[] = [
  {
    id: 'refund',
    category: '售后与退款',
    question: '顾客没有小票，可以申请退款吗？',
    hint: '含无凭证、授权额度与退款时效',
    icon: 'receipt',
  },
  {
    id: 'cleaning',
    category: '设备与清洁',
    question: '咖啡机闭店前需要完成哪些清洁工作？',
    hint: '冲煮头、奶路与每周保养',
    icon: 'coffee',
  },
  {
    id: 'onboarding',
    category: '员工培训',
    question: '新员工入职第一天需要完成哪些培训？',
    hint: '时间表、合规课程与带训考核',
    icon: 'graduation',
  },
]
