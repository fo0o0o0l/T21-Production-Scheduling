// Vue Router 路由表（对应规范第 7.5 节全部 5 个控制台视图）
// 调用方：src/main.js 与 src/layouts/MainLayout.vue。
import { createRouter, createWebHistory } from 'vue-router'
import LineMonitorView from '@/views/LineMonitorView.vue'
import OrdersResourcesView from '@/views/OrdersResourcesView.vue'
import AgentCenterView from '@/views/AgentCenterView.vue'
import SchedulingConsoleView from '@/views/SchedulingConsoleView.vue'
import ExperimentsView from '@/views/ExperimentsView.vue'

const routes = [
  { path: '/', redirect: '/monitor' },
  { path: '/monitor', name: 'monitor', component: LineMonitorView, meta: { title: '产线数字孪生监控' } },
  { path: '/orders', name: 'orders', component: OrdersResourcesView, meta: { title: '订单与资源管理' } },
  { path: '/agents', name: 'agents', component: AgentCenterView, meta: { title: '多 Agent 协商中心' } },
  { path: '/scheduling', name: 'scheduling', component: SchedulingConsoleView, meta: { title: '智能调度与实时重调度' } },
  { path: '/experiments', name: 'experiments', component: ExperimentsView, meta: { title: '实验对比分析' } }
]

export const router = createRouter({
  history: createWebHistory(),
  routes
})
