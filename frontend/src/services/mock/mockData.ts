import type { ChatSource, DocumentChunk, DocumentItem, ObservabilitySummary, ToolAuditEvent } from '@/types/api'

function daysAgo(days: number, hour = 10): string {
  const date = new Date()
  date.setDate(date.getDate() - days)
  date.setHours(hour, 24, 0, 0)
  return date.toISOString()
}

export const MOCK_DOCUMENTS: DocumentItem[] = [
  {
    document_id: '8c5b1a6f9f9d4e85a245c7880f7a48b2',
    filename: '顾客退款与售后处理规范_v3.2.pdf',
    file_path: 'knowledge/运营制度/顾客退款与售后处理规范_v3.2.pdf',
    file_size: 382_400,
    status: 'indexed',
    total_chunks: 46,
    error_message: null,
    created_at: daysAgo(18, 9),
    updated_at: daysAgo(3, 16),
    version: 'v3.2',
  },
  {
    document_id: 'a1f4c2d8e6b94f0a9c3d7e5b2f8a1c64',
    filename: '咖啡机闭店清洁与保养SOP_v2.4.pdf',
    file_path: 'knowledge/门店设备/咖啡机闭店清洁与保养SOP_v2.4.pdf',
    file_size: 214_600,
    status: 'indexed',
    total_chunks: 28,
    error_message: null,
    created_at: daysAgo(26, 11),
    updated_at: daysAgo(6, 10),
    version: 'v2.4',
  },
  {
    document_id: 'b7e2d9c4a6f14e8b9d0c3a5e7f2b6c81',
    filename: '新员工入职培训手册_v1.8.pdf',
    file_path: 'knowledge/员工培训/新员工入职培训手册_v1.8.pdf',
    file_size: 560_200,
    status: 'indexed',
    total_chunks: 64,
    error_message: null,
    created_at: daysAgo(41, 14),
    updated_at: daysAgo(9, 15),
    version: 'v1.8',
  },
  {
    document_id: 'c3d8e1f7a2b94c6e8d5f0a1b7e3c9d42',
    filename: '门店食品安全与效期管理制度_v4.1.pdf',
    file_path: 'knowledge/运营制度/门店食品安全与效期管理制度_v4.1.pdf',
    file_size: 430_100,
    status: 'indexed',
    total_chunks: 52,
    error_message: null,
    created_at: daysAgo(12, 10),
    updated_at: daysAgo(2, 18),
    version: 'v4.1',
  },
  {
    document_id: 'd9a1c5e3f7b24d8a6c0e2f4b8d1a7c53',
    filename: '会员积分与优惠券使用规范_v2.3.pdf',
    file_path: 'knowledge/会员运营/会员积分与优惠券使用规范_v2.3.pdf',
    file_size: 205_800,
    status: 'indexed',
    total_chunks: 31,
    error_message: null,
    created_at: daysAgo(22, 15),
    updated_at: daysAgo(5, 11),
    version: 'v2.3',
  },
  {
    document_id: 'e5b3a9d1c7f24e6b8a0c2d4f6e8b1a35',
    filename: '2024年春季促销活动手册.pdf',
    file_path: 'knowledge/历史归档/2024年春季促销活动手册.pdf',
    file_size: 156_300,
    status: 'indexed',
    total_chunks: 21,
    error_message: null,
    created_at: daysAgo(220, 10),
    updated_at: daysAgo(190, 10),
    version: 'v1.0',
  },
  {
    document_id: 'f2c6e8a1d3b54f7a9e0c1d5b8f3a7c62',
    filename: '外卖平台订单异常处理指引_v1.2.pdf',
    file_path: 'knowledge/门店运营/外卖平台订单异常处理指引_v1.2.pdf',
    file_size: 96_500,
    status: 'processing',
    total_chunks: 0,
    error_message: null,
    created_at: daysAgo(0, 9),
    updated_at: daysAgo(0, 9),
    version: 'v1.2',
  },
  {
    document_id: '1a2b3c4d5e6f47a8b9c0d1e2f3a4b5c6',
    filename: '门店设备报修流程_扫描件.pdf',
    file_path: 'knowledge/门店设备/门店设备报修流程_扫描件.pdf',
    file_size: 1_240_000,
    status: 'failed',
    total_chunks: 0,
    error_message: 'PDF 文本层缺失，无法提取有效文本',
    created_at: daysAgo(4, 13),
    updated_at: daysAgo(4, 13),
    version: 'v1.0',
  },
]

function chunk(
  documentId: string,
  index: number,
  page: number,
  content: string,
): DocumentChunk {
  return {
    chunk_id: `${documentId}-c${String(index).padStart(3, '0')}`,
    content,
    metadata: {
      document_id: documentId,
      chunk_id: `${documentId}-c${String(index).padStart(3, '0')}`,
      chunk_index: index,
      page_number: page,
      source: MOCK_DOCUMENTS.find((doc) => doc.document_id === documentId)?.file_path,
    },
  }
}

export const MOCK_CHUNKS: Record<string, DocumentChunk[]> = {
  '8c5b1a6f9f9d4e85a245c7880f7a48b2': [
    chunk(
      '8c5b1a6f9f9d4e85a245c7880f7a48b2',
      1,
      7,
      '5.1 无小票退款受理\n顾客无法出示纸质小票时，门店不得直接拒绝。值班伙伴应先引导顾客出示电子支付记录（微信/支付宝账单、银行卡扣款短信或电子发票），并核对支付时间、门店名称、订单金额与商品名称。信息一致的，可按正常售后流程受理退款。',
    ),
    chunk(
      '8c5b1a6f9f9d4e85a245c7880f7a48b2',
      2,
      8,
      '5.2 授权额度\n单笔退款金额不超过 50 元，由值班经理在 POS 端授权；50 元以上至 200 元，需店长电话确认并在《门店售后登记表》备注；超过 200 元，须提交区域运营复核，复核通过后方可操作。',
    ),
    chunk(
      '8c5b1a6f9f9d4e85a245c7880f7a48b2',
      3,
      8,
      '5.3 无法核验支付记录\n现金支付且无法提供任何支付凭证的订单，门店不得直接退款。伙伴应致谢并说明规则，登记顾客联系方式、到店时间与疑似订单信息，由店长在 24 小时内回访。严禁以“通融”名义私下退款或赠送等价商品。',
    ),
    chunk(
      '8c5b1a6f9f9d4e85a245c7880f7a48b2',
      4,
      9,
      '5.4 退款方式与时效\n退款原则上按原支付渠道原路退回。微信、支付宝订单通常在 1–3 个工作日到账；银行卡支付以发卡行处理时效为准。伙伴不得以现金替代原路退款，除非原渠道已关闭且店长完成审批。',
    ),
  ],
  'a1f4c2d8e6b94f0a9c3d7e5b2f8a1c64': [
    chunk(
      'a1f4c2d8e6b94f0a9c3d7e5b2f8a1c64',
      1,
      3,
      '2.1 闭店清洁总览\n每日闭店前需完成冲煮头反冲洗、奶路清洁、蒸汽棒擦拭、沥水盘清理与咖啡渣盒清空。清洁顺序应从冲煮系统到奶路，再到外部台面，避免交叉污染。',
    ),
    chunk(
      'a1f4c2d8e6b94f0a9c3d7e5b2f8a1c64',
      2,
      4,
      '2.2 冲煮头反冲洗\n装回盲碗，加入半勺专用清洁粉，启动反冲洗程序 10 秒、停止 10 秒，重复 5 次。随后取下盲碗，空放热水 30 秒，确认出水无泡沫与异味。清洁粉残留会直接影响风味，必须彻底冲净。',
    ),
    chunk(
      'a1f4c2d8e6b94f0a9c3d7e5b2f8a1c64',
      3,
      5,
      '2.3 奶路与蒸汽棒\n每杯奶咖制作完成后空放蒸汽 2 秒；闭店时拆下奶嘴与吸管，用食品级清洁液浸泡 15 分钟，再用清水冲净并晾干。蒸汽棒表面用湿布擦拭后保持干燥，禁止将整机浸水。',
    ),
    chunk(
      'a1f4c2d8e6b94f0a9c3d7e5b2f8a1c64',
      4,
      6,
      '2.4 每周深度保养\n每周一闭店后执行磨豆仓清理、冲泡头密封圈检查与水质滤芯压力确认。若发现出水流量低于 80 ml/10s、蒸汽压力不足或异常噪音，应在设备报修群提交工单并粘贴停用标识。',
    ),
  ],
  'b7e2d9c4a6f14e8b9d0c3a5e7f2b6c81': [
    chunk(
      'b7e2d9c4a6f14e8b9d0c3a5e7f2b6c81',
      1,
      4,
      '3.1 入职第一天时间表\n09:00 到店签到并领取工服与员工手册；09:30 完成门店安全与消防通道介绍；10:00 学习考勤、排班与员工餐制度；11:00 进入吧台观察区，学习洗手消毒与器具分区；14:00 完成食品安全基础培训；16:00 由带训伙伴进行当日复盘。',
    ),
    chunk(
      'b7e2d9c4a6f14e8b9d0c3a5e7f2b6c81',
      2,
      5,
      '3.2 必须完成的合规培训\n第一天必须完成《食品安全与个人卫生》《门店消防安全》《反骚扰与员工行为准则》三项线上课程，并通过 80 分及以上测验。未完成合规培训的新员工不得独立操作食品与现金。',
    ),
    chunk(
      'b7e2d9c4a6f14e8b9d0c3a5e7f2b6c81',
      3,
      6,
      '3.3 带训与考核\n带训伙伴需在《新员工带训记录表》逐项签字确认：仪容仪表、洗手消毒、浓缩萃取、奶泡制作、点单收银与闭店清洁。第 3 个班次结束前由店长完成基础岗位认证，未通过者延长带训期。',
    ),
    chunk(
      'b7e2d9c4a6f14e8b9d0c3a5e7f2b6c81',
      4,
      8,
      '3.4 第一天常见问题\n新员工当天不需要独立收银；遇到无法处理的顾客投诉，应第一时间请值班经理介入。员工餐与休息时间以门店排班表为准，试用期内如需调班，须提前 48 小时在排班系统提交申请。',
    ),
  ],
  'c3d8e1f7a2b94c6e8d5f0a1b7e3c9d42': [
    chunk(
      'c3d8e1f7a2b94c6e8d5f0a1b7e3c9d42',
      1,
      3,
      '4.1 效期标签\n所有开封原物料须粘贴效期标签，标明品名、开封时间、到期时间与操作人。牛奶开封后冷藏保存不得超过 24 小时；糖浆开封后常温保存 30 天；冷冻面团解冻后不得二次冷冻。',
    ),
    chunk(
      'c3d8e1f7a2b94c6e8d5f0a1b7e3c9d42',
      2,
      4,
      '4.2 冷藏与冷冻温度\n冷藏柜温度应保持在 0–4°C，冷冻柜不高于 -18°C。每班次开店、午高峰后与闭店前各记录一次温度；连续两次超出范围需立即转移物料并提交设备报修。',
    ),
    chunk(
      'c3d8e1f7a2b94c6e8d5f0a1b7e3c9d42',
      3,
      5,
      '4.3 临期与废弃\n到期前 2 小时的物料应转入临期专区并优先使用；到期的即食物料必须废弃并拍照留档，禁止改贴标签、延长效期或员工自行食用。废弃记录保存不少于 90 天。',
    ),
  ],
  'd9a1c5e3f7b24d8a6c0e2f4b8d1a7c53': [
    chunk(
      'd9a1c5e3f7b24d8a6c0e2f4b8d1a7c53',
      1,
      3,
      '6.1 积分补录\n顾客当日消费未累计积分时，可在 7 天内凭支付凭证到店申请补录。伙伴通过会员中心“积分补录”入口提交订单号，单笔补录上限 500 积分，超过上限需区域会员运营审批。',
    ),
    chunk(
      'd9a1c5e3f7b24d8a6c0e2f4b8d1a7c53',
      2,
      4,
      '6.2 优惠券使用\n优惠券须在有效期内使用，单笔订单限用一张，不可与其他折扣券叠加。员工不得代顾客拆单以规避用券限制。券核销后原则上不退回；订单全额退款时，系统自动返还仍在有效期内的优惠券。',
    ),
  ],
  'e5b3a9d1c7f24e6b8a0c2d4f6e8b1a35': [
    chunk(
      'e5b3a9d1c7f24e6b8a0c2d4f6e8b1a35',
      1,
      2,
      '2024 年春季“樱花季”活动已结束。活动期间购买指定饮品可获赠限定贴纸，第二杯半价仅限同一订单内使用。本手册仅供历史归档查询，当前门店不得继续执行活动规则。',
    ),
  ],
}

const documentById = (id: string) => MOCK_DOCUMENTS.find((doc) => doc.document_id === id)

function citationSource(documentId: string, chunkIndex: number): ChatSource {
  const doc = documentById(documentId)
  if (!doc) throw new Error(`未知演示文档 ${documentId}`)
  const target = MOCK_CHUNKS[documentId].find(
    (item) => item.metadata.chunk_index === chunkIndex,
  )
  if (!target) throw new Error(`未知演示 Chunk ${documentId}#${chunkIndex}`)
  return {
    document_id: documentId,
    chunk_id: target.chunk_id,
    source: doc.file_path ?? doc.filename,
    page_number: Number(target.metadata.page_number ?? 1),
    dense_score: 0.82 - chunkIndex * 0.03,
    dense_rank: chunkIndex,
    bm25_score: null,
    bm25_rank: null,
    rrf_score: null,
    rerank_score: null,
    content: target.content,
    filename: doc.filename,
    version: doc.version,
  }
}

export const DEMO_QUESTIONS = [
  {
    id: 'refund',
    category: '售后与退款',
    question: '顾客没有小票，可以申请退款吗？',
    hint: '含无凭证、授权额度与退款时效',
    icon: 'receipt' as const,
  },
  {
    id: 'cleaning',
    category: '设备与清洁',
    question: '咖啡机闭店前需要完成哪些清洁工作？',
    hint: '冲煮头、奶路与每周保养',
    icon: 'coffee' as const,
  },
  {
    id: 'onboarding',
    category: '员工培训',
    question: '新员工入职第一天需要完成哪些培训？',
    hint: '时间表、合规课程与带训考核',
    icon: 'graduation' as const,
  },
]

export interface MockAnswer {
  answer: string
  sources: ChatSource[]
  topic: 'refund' | 'cleaning' | 'training' | 'other'
}

const REFUND_DOC = '8c5b1a6f9f9d4e85a245c7880f7a48b2'
const CLEANING_DOC = 'a1f4c2d8e6b94f0a9c3d7e5b2f8a1c64'
const TRAINING_DOC = 'b7e2d9c4a6f14e8b9d0c3a5e7f2b6c81'
const FOOD_DOC = 'c3d8e1f7a2b94c6e8d5f0a1b7e3c9d42'

const REFUND_ANSWER: MockAnswer = {
  topic: 'refund',
  sources: [
    citationSource(REFUND_DOC, 1),
    citationSource(REFUND_DOC, 3),
    citationSource(REFUND_DOC, 4),
  ],
  answer: `可以，**没有小票并不等于不能退款**，但需要先完成支付记录核验。[资料 1]

### 受理条件

1. **核验电子支付记录**：请顾客出示微信/支付宝账单、银行卡扣款短信或电子发票，核对支付时间、门店名称、订单金额与商品。
2. **确认商品一致**：商品名称、杯型与数量需和顾客描述一致，必要时请值班经理共同确认。
3. **按金额分级授权**：
   - 单笔 ≤ 50 元：值班经理在 POS 端授权；
   - 50–200 元：店长电话确认并登记；
   - 超过 200 元：提交区域运营复核。

### 无法核验时

现金支付且无法提供任何凭证的订单，**不得直接退款**。请登记顾客联系方式、到店时间和疑似订单信息，由店长在 24 小时内回访，严禁私下“通融”退款。[资料 2]

> 退款原则上按原支付渠道原路退回，微信/支付宝通常 1–3 个工作日到账。[资料 3]`,
}

const REFUND_FOLLOWUP: MockAnswer = {
  topic: 'refund',
  sources: [citationSource(REFUND_DOC, 3), citationSource(REFUND_DOC, 1)],
  answer: `接着上面的流程，如果顾客**小票丢失且用现金支付**，处理重点从“核验支付”转为“登记与回访”：[资料 1]

1. 先致谢并说明门店规则，不要直接拒绝或与顾客争辩；
2. 登记顾客姓名、联系方式、到店时间、疑似订单与金额；
3. 由店长在 **24 小时内**回访确认；
4. 全程在《门店售后登记表》留痕，**不得私下退款或赠送等价商品**。

如果顾客能提供电子支付记录，则仍按正常无小票退款流程受理，并按照金额分级授权。[资料 2]`,
}

const CLEANING_ANSWER: MockAnswer = {
  topic: 'cleaning',
  sources: [citationSource(CLEANING_DOC, 1), citationSource(CLEANING_DOC, 2), citationSource(CLEANING_DOC, 3)],
  answer: `闭店清洁建议按 **冲煮系统 → 奶路 → 外部台面** 的顺序完成，避免交叉污染。[资料 1]

### 必做清单

- **冲煮头反冲洗**：装回盲碗，加入半勺专用清洁粉，反冲洗 10 秒、停止 10 秒，重复 5 次；随后空放热水 30 秒，确认无泡沫与异味。[资料 2]
- **奶路与蒸汽棒**：每杯奶咖后空放蒸汽 2 秒；闭店拆下奶嘴与吸管，用食品级清洁液浸泡 15 分钟，清水冲净并晾干。[资料 3]
- **沥水盘与咖啡渣盒**：清空、冲洗并擦干，避免异味和虫害。
- **外部台面**：使用食品级消毒液擦拭，蒸汽棒保持干燥，**禁止整机浸水**。

### 每周额外保养

每周一闭店后清理磨豆仓、检查冲泡头密封圈与滤芯压力。若出水流量低于 **80 ml/10s** 或出现异常噪音，应提交设备报修并粘贴停用标识。`,
}

const TRAINING_ANSWER: MockAnswer = {
  topic: 'training',
  sources: [citationSource(TRAINING_DOC, 1), citationSource(TRAINING_DOC, 2), citationSource(FOOD_DOC, 2)],
  answer: `新员工入职第一天以 **合规培训 + 吧台观察** 为主，不安排独立收银。[资料 1]

### 第一天时间表

| 时间 | 安排 |
| --- | --- |
| 09:00 | 到店签到，领取工服与员工手册 |
| 09:30 | 门店安全与消防通道介绍 |
| 10:00 | 考勤、排班与员工餐制度 |
| 11:00 | 吧台观察区：洗手消毒与器具分区 |
| 14:00 | 食品安全基础培训 |
| 16:00 | 带训伙伴当日复盘 |

### 必须完成的合规课程

第一天须完成《食品安全与个人卫生》《门店消防安全》《反骚扰与员工行为准则》三项课程，并取得 **80 分及以上**；未完成者不得独立操作食品与现金。[资料 2]

食品安全部分还要掌握效期标签与冷藏温度要求：冷藏 **0–4°C**、冷冻不高于 **-18°C**，每班次记录温度。[资料 3]

带训伙伴会在《新员工带训记录表》逐项签字，第 3 个班次结束前由店长完成基础岗位认证。`,
}

const FOLLOWUPS: Record<string, MockAnswer> = {
  refund: {
    topic: 'refund',
    sources: [citationSource(REFUND_DOC, 4), citationSource(REFUND_DOC, 2)],
    answer: `结合上一轮的退款场景，补充两个容易出错的点：[资料 1]

- **退款必须原路退回**，不得用现金替代，除非原支付渠道已关闭且店长完成审批；
- 微信/支付宝通常 **1–3 个工作日**到账，银行卡以发卡行时效为准，向顾客说明时不要承诺“立即到账”。

如果需要突破常规授权额度，请先完成分级审批再操作，避免先退款后补流程。[资料 2]`,
  },
  cleaning: {
    topic: 'cleaning',
    sources: [citationSource(CLEANING_DOC, 4), citationSource(CLEANING_DOC, 2)],
    answer: `补充每周深度保养的检查点：[资料 1]

1. 清理磨豆仓残粉，检查是否有结块或油垢；
2. 检查冲泡头密封圈是否老化、漏水；
3. 确认水质滤芯压力正常；
4. 若出水流量低于 **80 ml/10s**、蒸汽压力不足或出现异常噪音，立即提交设备报修并粘贴停用标识。

日常反冲洗仍需每天执行，不能以周保养替代。[资料 2]`,
  },
  training: {
    topic: 'training',
    sources: [citationSource(TRAINING_DOC, 3), citationSource(FOOD_DOC, 2)],
    answer: `接着入职培训的问题，第一周的关键是**带训签字与岗位认证**：[资料 1]

- 带训伙伴逐项确认仪容仪表、洗手消毒、浓缩萃取、奶泡制作、点单收银与闭店清洁；
- 第 3 个班次结束前由店长完成基础岗位认证；
- 未通过者延长带训期，不安排独立值班。

食品安全记录也会纳入认证：冷藏与冷冻温度每班次记录，连续两次超标需转移物料并报修设备。[资料 2]`,
  },
}

function matchTopic(question: string): MockAnswer['topic'] {
  if (/退款|小票|售后|退货|凭证|原路/.test(question)) return 'refund'
  if (/咖啡机|清洁|闭店|反冲洗|奶路|保养|蒸汽棒/.test(question)) return 'cleaning'
  if (/新员工|入职|培训|带训|第一天|认证/.test(question)) return 'training'
  return 'other'
}

export function buildMockAnswer(
  question: string,
  previousTopic: MockAnswer['topic'] | null,
): MockAnswer {
  const normalized = question.trim()
  const topic = matchTopic(normalized)
  const isShortFollowUp = normalized.length <= 28

  if (
    topic === 'refund' &&
    previousTopic === 'refund' &&
    /小票|现金|凭证|记录|回访/.test(normalized) &&
    isShortFollowUp
  ) {
    return REFUND_FOLLOWUP
  }

  if (topic === 'refund') return REFUND_ANSWER
  if (topic === 'cleaning') return CLEANING_ANSWER
  if (topic === 'training') return TRAINING_ANSWER

  if (previousTopic && previousTopic !== 'other' && isShortFollowUp) {
    return FOLLOWUPS[previousTopic]
  }

  return {
    topic: 'other',
    sources: [],
    answer: `我暂时没有在现有运营知识库中找到与「${normalized}」直接对应的 SOP。

建议补充以下信息后再试：

- 涉及的门店与岗位（例如：徐汇滨江店 · 值班经理）
- 具体的业务场景（退款、清洁、培训、食品安全等）
- 期望依据的制度名称或版本

如果这是新的业务问题，可以联系运营编辑补充文档后再查询。`,
  }
}

export const MOCK_AUDIT_EVENTS: ToolAuditEvent[] = [
  {
    event_id: 'audit-demo-001',
    occurred_at: daysAgo(0, 14),
    event: 'executed',
    operation_id: 'op-demo-9f2c41a7',
    tool_name: 'delete_document',
    actor_hash: 'c81e728d9d4c2f63',
    outcome: '执行成功：已软删除数据库记录',
    trace_id: 'tr-demo-6a1f',
    document_id: 'd9a1c5e3f7b24d8a6c0e2f4b8d1a7c53',
    error_type: null,
  },
  {
    event_id: 'audit-demo-002',
    occurred_at: daysAgo(1, 16),
    event: 'requested',
    operation_id: 'op-demo-3b7e22d1',
    tool_name: 'delete_document',
    actor_hash: 'c81e728d9d4c2f63',
    outcome: '等待用户确认',
    trace_id: 'tr-demo-3c9a',
    document_id: 'e5b3a9d1c7f24e6b8a0c2d4f6e8b1a35',
    error_type: null,
  },
  {
    event_id: 'audit-demo-003',
    occurred_at: daysAgo(1, 16),
    event: 'confirmed',
    operation_id: 'op-demo-3b7e22d1',
    tool_name: 'delete_document',
    actor_hash: 'c81e728d9d4c2f63',
    outcome: '已确认，开始执行',
    trace_id: 'tr-demo-3c9a',
    document_id: 'e5b3a9d1c7f24e6b8a0c2d4f6e8b1a35',
    error_type: null,
  },
  {
    event_id: 'audit-demo-004',
    occurred_at: daysAgo(3, 11),
    event: 'permission_denied',
    operation_id: null,
    tool_name: 'delete_document',
    actor_hash: '45c48cce2e2d7fbdea1afc51c7c6ad26',
    outcome: 'role=viewer 无权执行删除',
    trace_id: 'tr-demo-77b1',
    document_id: null,
    error_type: 'ToolPermissionError',
  },
  {
    event_id: 'audit-demo-005',
    occurred_at: daysAgo(5, 9),
    event: 'expired',
    operation_id: 'op-demo-1e8d55c0',
    tool_name: 'delete_document',
    actor_hash: 'c81e728d9d4c2f63',
    outcome: '确认窗口超时',
    trace_id: 'tr-demo-0f2a',
    document_id: '1a2b3c4d5e6f47a8b9c0d1e2f3a4b5c6',
    error_type: 'ToolExpiredError',
  },
]

export const MOCK_OBSERVABILITY_SUMMARY: ObservabilitySummary = {
  enabled: true,
  source: 'process',
  requests_total: 1_284,
  requests_in_progress: 1,
  request_errors_total: 7,
  average_latency_ms: 1_862.4,
  p50_latency_ms: 1_420.5,
  p95_latency_ms: 3_780.2,
  llm_calls_total: 2_731,
  llm_errors_total: 4,
  prompt_tokens_total: 1_842_600,
  completion_tokens_total: 386_400,
  total_tokens: 2_229_000,
  estimated_cost_usd: 0,
  span_total: 9_412,
  span_errors_total: 12,
  endpoint_requests: [
    { method: 'POST', path: '/api/v1/chat', status_code: 200, count: 864 },
    { method: 'GET', path: '/api/v1/documents/', status_code: 200, count: 198 },
    { method: 'POST', path: '/api/v1/tools/documents/delete/request', status_code: 202, count: 12 },
    { method: 'GET', path: '/api/v1/tools/audit', status_code: 200, count: 36 },
    { method: 'POST', path: '/api/v1/documents/upload', status_code: 202, count: 9 },
  ],
  recent_traces: [
    {
      trace_id: 'tr-demo-6a1f',
      method: 'POST',
      path: '/api/v1/chat',
      status_code: 200,
      status: 'ok',
      duration_ms: 1_648.2,
      error_type: null,
      llm_calls: 2,
      total_tokens: 2_180,
      estimated_cost_usd: 0,
      spans: [
        { name: 'conversation.prepare', duration_ms: 86.4, status: 'ok', error_type: null, attributes: {} },
        { name: 'agent.intent_router', duration_ms: 212.8, status: 'ok', error_type: null, attributes: {} },
        { name: 'retrieve', duration_ms: 346.1, status: 'ok', error_type: null, attributes: {} },
        { name: 'generate', duration_ms: 912.5, status: 'ok', error_type: null, attributes: {} },
      ],
    },
    {
      trace_id: 'tr-demo-3c9a',
      method: 'POST',
      path: '/api/v1/tools/operations/op-demo-3b7e22d1/confirm',
      status_code: 200,
      status: 'ok',
      duration_ms: 384.7,
      error_type: null,
      llm_calls: 0,
      total_tokens: 0,
      estimated_cost_usd: 0,
      spans: [
        { name: 'tool.delete_document.confirm', duration_ms: 380.2, status: 'ok', error_type: null, attributes: {} },
      ],
    },
    {
      trace_id: 'tr-demo-0f2a',
      method: 'POST',
      path: '/api/v1/tools/operations/op-demo-1e8d55c0/confirm',
      status_code: 410,
      status: 'client_error',
      duration_ms: 12.4,
      error_type: 'ToolExpiredError',
      llm_calls: 0,
      total_tokens: 0,
      estimated_cost_usd: 0,
      spans: [],
    },
  ],
}
