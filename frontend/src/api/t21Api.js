// T21 全量 REST 接口客户端（对接仿真、调度、扰动重调度、实验及 C 模块兼容探测）
// 调用方：src/stores/systemStore.js 与各 Vue 页面。
import { http } from './http'

export const t21Api = {
  // 健康检查与总览
  getHealth: () => http.get('/health'),
  getOverview: () => http.get('/simulation/overview'),
  getSimulationState: () => http.get('/simulation/state'),

  // 仿真控制
  startSimulation: (payload = { seed: 42, step_minutes: 0 }) => http.post('/simulation/start', payload),
  stepSimulation: (payload = { delta_minutes: 15 }) => http.post('/simulation/step', payload),
  stopSimulation: () => http.post('/simulation/stop'),
  resetSimulation: () => http.post('/simulation/reset'),

  // 调度与 Pareto
  runScheduling: (payload) => http.post('/scheduling/run', payload),
  getLatestSchedule: () => http.get('/scheduling/latest'),
  getScheduleDetail: (scheduleId) => http.get(`/scheduling/${scheduleId}`),
  getParetoFront: (scheduleId) => http.get(`/scheduling/${scheduleId}/pareto`),

  // 扰动注入与重调度对比
  injectEvent: (payload) => http.post('/events/inject', payload),
  listEvents: (params) => http.get('/events', { params }),

  // 对比实验
  runExperiments: (payload = { seed: 42 }) => http.post('/experiments/run', payload),
  getExperimentResults: (params) => http.get('/experiments/results', { params }),

  // 成员 C 接口（未合入 dev 前返回 404，由页面友好提示并降级展示 overview 数据）
  createOrder: (payload) => http.post('/orders', payload),
  listOrders: () => http.get('/orders'),
  listAgents: () => http.get('/agents'),
  listAgentMessages: (params) => http.get('/agents/messages', { params })
}
