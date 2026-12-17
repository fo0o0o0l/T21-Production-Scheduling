// T21 全量 REST 接口客户端：集中封装所有后端 API 调用（禁止在组件内散落写死路径）
// 调用方：src/stores/systemStore.js 与 OrdersResourcesView.vue。
import { http } from './http'

// 导出统一接口对象，按业务域划分为总览、仿真控制、调度、扰动、实验与 C 模块订单接口
export const t21Api = {
  /** 查询健康状态与表数量；给系统联调自检调用。 */
  getHealth: () => http.get('/health'),
  /** 获取产线全量聚合快照（含过渡模式标识）；给 systemStore.fetchOverview 调用。 */
  getOverview: () => http.get('/simulation/overview'),
  /** 只读获取最新仿真状态；给状态同步调用。 */
  getSimulationState: () => http.get('/simulation/state'),

  /** 启动仿真；给 systemStore.startSim 调用。 */
  startSimulation: (payload = { seed: 42, step_minutes: 0 }) => http.post('/simulation/start', payload),
  /** 单步推进仿真时钟；给 systemStore.stepSim 调用。 */
  stepSimulation: (payload = { delta_minutes: 15 }) => http.post('/simulation/step', payload),
  /** 暂停仿真；给 systemStore.stopSim 调用。 */
  stopSimulation: () => http.post('/simulation/stop'),
  /** 重置仿真时钟与状态；给 systemStore.resetSim 调用。 */
  resetSimulation: () => http.post('/simulation/reset'),
  /** 一键恢复出厂基准数据；给 systemStore.factoryReset 调用。 */
  factoryResetSimulation: () => http.post('/simulation/factory-reset'),

  /** 执行指定调度算法并下发仿真；给 systemStore.runScheduling 调用。 */
  runScheduling: (payload) => http.post('/scheduling/run', payload),
  /** 获取最近一次调度方案；给页面恢复展示调用。 */
  getLatestSchedule: () => http.get('/scheduling/latest'),
  /** 按方案 ID 查询调度详情；给调度详情回溯调用。 */
  getScheduleDetail: (scheduleId) => http.get(`/scheduling/${scheduleId}`),
  /** 查询指定方案的 Pareto 非支配解集；给 Pareto 预览调用。 */
  getParetoFront: (scheduleId) => http.get(`/scheduling/${scheduleId}/pareto`),

  /** 实时注入扰动并触发重调度对比；给 systemStore.injectDisturbance 调用。 */
  injectEvent: (payload) => http.post('/events/inject', payload),
  /** 查询历史扰动事件列表；给 systemStore.fetchEvents 调用。 */
  listEvents: (params) => http.get('/events', { params }),

  /** 批量运行 FIFO vs GA 对照实验（放宽至 120s 适配多代进化耗时）；给 systemStore.runExperiments 调用。 */
  runExperiments: (payload = { seed: 42 }) => http.post('/experiments/run', payload, { timeout: 120000 }),
  /** 查询持久化实验汇总明细；给 systemStore.fetchExperiments 调用。 */
  getExperimentResults: (params) => http.get('/experiments/results', { params }),

  /** 成员 C 订单与智能体路由；给 OrdersResourcesView 与状态联调调用。 */
  createOrder: (payload) => http.post('/orders', payload),
  listOrders: () => http.get('/orders'),
  listAgents: () => http.get('/agents/context'),
  listAgentMessages: (params) => http.get('/agents/messages', { params })
}
