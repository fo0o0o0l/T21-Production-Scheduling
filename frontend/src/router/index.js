// 前端路由配置：注册规范第 7.5 节规定的全部 5 个控制台视图页面
// 调用方：src/main.js 注册路由，src/layouts/MainLayout.vue 读取导航跳转与页面标题。
import { createRouter, createWebHistory } from 'vue-router'
import LineMonitorView from '@/views/LineMonitorView.vue'
import OrdersResourcesView from '@/views/OrdersResourcesView.vue'
import AgentCenterView from '@/views/AgentCenterView.vue'
import SchedulingConsoleView from '@/views/SchedulingConsoleView.vue'
import ExperimentsView from '@/views/ExperimentsView.vue'

// 路由表：meta.title 会自动同步到 MainLayout 顶栏标题
const routes = [
  { path: '/', redirect: '/monitor' },
  { path: '/monitor', name: 'monitor', component: LineMonitorView, meta: { title: '产线数字孪生监控' } },
  { path: '/orders', name: 'orders', component: OrdersResourcesView, meta: { title: '订单与资源管理' } },
  { path: '/agents', name: 'agents', component: AgentCenterView, meta: { title: '多 Agent 协商中心' } },
  { path: '/scheduling', name: 'scheduling', component: SchedulingConsoleView, meta: { title: '智能调度与实时重调度' } },
  { path: '/experiments', name: 'experiments', component: ExperimentsView, meta: { title: '实验对比分析' } }
]

// 导出路由实例供 src/main.js 挂载
export const router = createRouter({
  history: createWebHistory(),
  routes
})
