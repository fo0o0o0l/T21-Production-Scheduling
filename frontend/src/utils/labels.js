// 全站前端统一中文映射与报文翻译字典（保持后端 API 枚举契约不变）
// 调用方：全部 views/*.vue 与 components/*.vue。

const MACHINE_STATUS_MAP = {
  IDLE: '空闲待命',
  BUSY: '加工中',
  DOWN: '故障停机',
  MAINTENANCE: '计划维护'
}

const MACHINE_TYPE_MAP = {
  CNC: '数控精加工机',
  CNC_FLEX: '柔性数控复合机',
  WELD: '焊接热处理机',
  WELD_FLEX: '柔性焊装复合机',
  ASSEMBLY: '总装检测台'
}

const ORDER_STATUS_MAP = {
  PENDING: '待排产',
  SCHEDULED: '已排产',
  PROCESSING: '生产中',
  COMPLETED: '已完成',
  CANCELLED: '已取消'
}

const TASK_STATUS_MAP = {
  WAITING: '等待中',
  SCHEDULED: '待开工',
  READY: '已就绪',
  RUNNING: '加工中',
  COMPLETED: '已完成',
  INTERRUPTED: '故障中断',
  FAILED: '执行失败'
}

const WORKER_STATUS_MAP = {
  IDLE: '在岗空闲',
  BUSY: '正在操作',
  OFF_DUTY: '未当班'
}

const SKILL_MAP = {
  SKILL_CNC: '精密机加工',
  SKILL_WELD: '焊接热处理',
  SKILL_ASSEMBLY: '总装检测'
}

const PROCESS_MAP = {
  P001: '精密机加工',
  P002: '焊接热处理',
  P003: '总装检测'
}

const ALGORITHM_MAP = {
  GA_CONTRACT_NET: '智能协同调度（遗传+合同网）',
  NSGA2: '多目标帕累托寻优',
  HEURISTIC: '交期换型启发式',
  FIFO: '先到先排基准'
}

const SCENARIO_MAP = {
  baseline: '正常生产基准',
  new_order: '紧急插单扰动',
  machine_failure: '设备故障扰动',
  material_shortage: '物料短缺扰动',
  hybrid: '复合扰动'
}

const AGENT_ROLE_MAP = {
  SCHEDULER: '调度中枢',
  MATERIAL: '物料管家',
  DEVICE: '设备代理',
  ORDER: '订单代理'
}

const AGENT_STATUS_MAP = {
  ACTIVE: '运行中',
  IDLE: '空闲待命',
  BUSY: '加工中',
  DOWN: '故障停机',
  FAULT: '故障停机',
  MAINTENANCE: '计划维护',
  PENDING: '待排产',
  SCHEDULED: '已排产',
  PROCESSING: '生产中',
  COMPLETED: '已完成',
  CANCELLED: '已取消'
}

const MESSAGE_TYPE_MAP = {
  CFP: '发起招标',
  PROPOSE: '设备报价',
  ACCEPT: '中标派单',
  REJECT: '未中标',
  INFORM: '结果广播',
  FAILURE: '异常告警'
}

const REASON_MAP = {
  spindle_overheat: '主轴过热停机',
  unexpected_failure: '突发故障停机',
  fault: '设备故障',
  exp_fault: '实验模拟故障',
  MACHINE_FAILURE: '设备故障',
  MAINTENANCE: '计划维护'
}

/** 格式化设备运行状态为中文。 */
export const formatMachineStatus = (v) => MACHINE_STATUS_MAP[v] || v || '未知'

/** 格式化设备类型为中文。 */
export const formatMachineType = (v) => MACHINE_TYPE_MAP[v] || v || '-'

/** 格式化订单状态为中文。 */
export const formatOrderStatus = (v) => ORDER_STATUS_MAP[v] || v || '未知'

/** 格式化任务状态为中文。 */
export const formatTaskStatus = (v) => TASK_STATUS_MAP[v] || v || '未知'

/** 格式化人员状态为中文。 */
export const formatWorkerStatus = (v) => WORKER_STATUS_MAP[v] || v || '未知'

/** 格式化技能标签为中文。 */
export const formatSkill = (v) => SKILL_MAP[v] || v || '-'

/** 格式化工序编号为中文名称。 */
export const formatProcess = (v) => PROCESS_MAP[v] || v || '-'

/** 格式化逗号/数组形式工序列表为中文。 */
export const formatProcessList = (ids) => (ids || []).map((id) => `${id}(${formatProcess(id)})`).join('、') || '-'

/** 格式化调度算法为中文。 */
export const formatAlgorithm = (v) => ALGORITHM_MAP[v] || v || '-'

/** 格式化实验场景为中文。 */
export const formatScenario = (v) => SCENARIO_MAP[v] || v || '-'

/** 格式化故障/不可用原因为中文。 */
export const formatReason = (v) => REASON_MAP[v] || v || '设备故障'

/** 格式化智能体角色为中文。 */
export const formatAgentRole = (v) => AGENT_ROLE_MAP[v] || v || '-'

/** 格式化智能体运行状态为中文。 */
export const formatAgentStatus = (v) => AGENT_STATUS_MAP[v] || v || '-'

/** 把智能体英文编号（如 AGENT_DEVICE_M001）转成通俗中文名。 */
export function formatAgentName(agentId) {
  if (!agentId) return '-'
  if (agentId === 'AGENT_SCHEDULER') return '调度协调中枢'
  if (agentId === 'AGENT_MATERIAL') return '物料齐套管家'
  if (agentId.startsWith('AGENT_DEVICE_')) return `${agentId.replace('AGENT_DEVICE_', '')} 设备代理`
  if (agentId.startsWith('AGENT_ORDER_')) return `订单 ${agentId.replace('AGENT_ORDER_', '')} 代理`
  return agentId
}

/** 把智能体英文简介转成易懂中文摘要。 */
export function formatAgentSummary(agent) {
  if (!agent) return ''
  const raw = agent.summary || ''
  // 匹配设备摘要如 "CNC_FLEX 支持 P001,P002"
  const devMatch = raw.match(/^([A-Z_]+)\s+支持\s+(.+)$/)
  if (devMatch) {
    const procs = devMatch[2].split(',').map((p) => formatProcess(p.trim())).join('、')
    return `${formatMachineType(devMatch[1])}，可加工：${procs}`
  }
  return raw
}

/** 格式化合同网消息类型为中文。 */
export const formatMessageType = (v) => MESSAGE_TYPE_MAP[v] || v || '-'

/** 把合同网原始 JSON 载荷翻译成通俗的一句中文协商说明。 */
export function formatMessageContent(msg) {
  if (!msg) return ''
  const p = msg.payload || {}
  const t = msg.message_type
  const stage = p.stage

  if (stage === 'ORDER_REQUEST') {
    const due = p.due_time !== undefined && p.due_time !== null ? `，要求第 ${Number(p.due_time).toFixed(1)} 分前交付` : ''
    return `订单需求提报：产品 ${p.product_type || '-'} 共 ${p.quantity ?? '-'} 件${due}（含 ${p.step_count ?? '-'} 道工序）`
  }
  if (stage === 'MATERIAL_CHECK') {
    const statusText = p.feasible === false ? '存在短缺待补货' : '库存齐套放行'
    const mats = (p.material_ids || []).length ? `涉及物料 ${(p.material_ids || []).join('、')}，` : ''
    return `物料齐套核查：${mats}${statusText}，最早齐套时刻第 ${Number(p.earliest_available_time || 0).toFixed(1)} 分`
  }
  if (stage === 'URGENT_ORDER_INSERT') {
    return `紧急插单上报：新单 ${p.order_id || ''}（产品 ${p.product_type || '-'} × ${p.quantity ?? '-'} 件，交期 ${Number(p.due_time || 0).toFixed(1)} 分），请求立即重排`
  }
  if (stage === 'RESCHEDULE_COMPLETE') {
    return `重调度闭环完成：新方案 ${p.schedule_id || ''} 已下发（调整 ${p.affected_count ?? 0} 道工序，耗时 ${p.reschedule_seconds ?? '-'} s）`
  }

  if (t === 'CFP') {
    const prod = p.product_type ? `产品 ${p.product_type} ` : ''
    const proc = p.process_id ? `${formatProcess(p.process_id)}(${p.process_id})` : '当前工序'
    return `公开招标：征集可加工 ${prod}「${proc}」的空闲设备`
  }
  if (t === 'PROPOSE') {
    if (p.feasible === false) {
      return `无法承接：${p.reason || '设备当前忙或能力不匹配'}`
    }
    if (p.estimated_start_time !== undefined && p.estimated_end_time !== undefined) {
      const setup = Number(p.estimated_setup_time || 0)
      const setupText = setup > 0 ? `，含换型 ${setup.toFixed(1)} 分` : '，无需换型'
      return `设备投标：可在第 ${Number(p.estimated_start_time).toFixed(1)}~${Number(p.estimated_end_time).toFixed(1)} 分加工${setupText}（综合报价分 ${Number(p.bid_score || 0).toFixed(1)}）`
    }
    if (p.unit_time !== undefined) {
      return `设备报价：单件耗时 ${p.unit_time} 分钟`
    }
    return '提交投标报价'
  }
  if (t === 'ACCEPT') {
    const mid = p.machine_id ? `${p.machine_id} 设备` : '该设备'
    const workers = (p.worker_ids || []).length ? `，操作员 ${(p.worker_ids || []).join('、')}` : ''
    if (p.start_time !== undefined && p.end_time !== undefined) {
      return `中标确认：指派 ${mid} 于第 ${Number(p.start_time).toFixed(1)}~${Number(p.end_time).toFixed(1)} 分执行${workers}`
    }
    return `中标确认：指派 ${mid} 承接本工序任务${workers}`
  }
  if (t === 'REJECT') {
    const mid = p.machine_id ? `${p.machine_id} ` : ''
    return `通知落选：综合更优方案已选 ${p.winner_machine_id || '其他设备'}，感谢 ${mid}参与竞标`
  }
  if (t === 'INFORM') {
    return `全线广播：调度方案 ${p.schedule_id || ''} 已生成，共下发 ${p.task_count ?? ''} 道工序任务`
  }
  if (t === 'FAILURE') {
    if (p.event_type === 'MACHINE_FAILURE') {
      return `异常告警：${p.machine_id} 故障停机 [${p.down_start}~${p.down_end} 分]，波及 ${p.affected_count ?? 0} 道工序，请求重调度`
    }
    if (p.event_type === 'MATERIAL_SHORTAGE') {
      return `异常告警：物料 ${p.material_id} 突发短缺 ${p.shortage_qty}，预计第 ${p.restock_time} 分补货 ${p.restock_qty}，请求重调度`
    }
    return `异常告警：${p.reason || p.detail || '执行受阻，请求重调度'}`
  }
  return JSON.stringify(p)
}
