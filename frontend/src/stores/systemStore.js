// 全局 Pinia 状态仓库（useSystemStore）：跨页面共享孪生快照、调度方案、帕累托预览、重调度对比与实时推送状态
// 调用方：MainLayout.vue 与全部 5 个 views/*.vue 页面。
import { defineStore } from 'pinia'
import { t21Api } from '@/api/t21Api'
import { SimulationWsClient } from '@/api/wsClient'

let autoStepTimer = null
let autoStepping = false

// 各倍速档位对应的真实定时器间隔与单步仿真分钟跨度
const SPEED_CONFIG = {
  1: { intervalMs: 1500, stepMinutes: 10 },
  2: { intervalMs: 1200, stepMinutes: 20 },
  5: { intervalMs: 900, stepMinutes: 40 }
}

function clearAutoStepTimer() {
  if (autoStepTimer) {
    clearInterval(autoStepTimer)
    autoStepTimer = null
  }
  autoStepping = false
}

// 随仿真推进或 WS 推送同步更新四类 Agent 活跃时钟、设备状态与中枢进度摘要
function syncAgentStatusesFromState(store, nextState) {
  if (!nextState || !Array.isArray(store.agentStatuses) || !store.agentStatuses.length) return
  const now = Number(nextState.simulation_time || 0)
  const machineMap = new Map((nextState.machines || []).map((m) => [m.machine_id, m]))
  const orderMap = new Map((nextState.orders || []).map((o) => [o.order_id, o]))
  const tasks = nextState.tasks || []
  const runningTasks = tasks.filter((t) => t.status === 'RUNNING')
  const completedCount = tasks.filter((t) => t.status === 'COMPLETED').length

  store.agentStatuses = store.agentStatuses.map((agent) => {
    if (agent.role === 'SCHEDULER') {
      return {
        ...agent,
        status: store.running || runningTasks.length ? 'ACTIVE' : 'IDLE',
        last_active_time: now,
        summary: `统筹 ${(nextState.orders || []).length} 个订单 · 在制 ${runningTasks.length} 道 · 已完工 ${completedCount}/${tasks.length} 道`
      }
    }
    if (agent.role === 'MATERIAL') {
      return { ...agent, last_active_time: now }
    }
    if (agent.role === 'DEVICE') {
      const mid = agent.agent_id.replace('AGENT_DEVICE_', '')
      const machine = machineMap.get(mid)
      return machine ? { ...agent, status: machine.status, last_active_time: now } : { ...agent, last_active_time: now }
    }
    if (agent.role === 'ORDER') {
      const oid = agent.agent_id.replace('AGENT_ORDER_', '')
      const order = orderMap.get(oid)
      return order ? { ...agent, status: order.status, last_active_time: now } : { ...agent, last_active_time: now }
    }
    return agent
  })
}

function startAutoStepper(store) {
  clearAutoStepTimer()
  const cfg = SPEED_CONFIG[store.simSpeed] || SPEED_CONFIG[1]
  autoStepTimer = setInterval(async () => {
    if (!store.running || autoStepping) return
    autoStepping = true
    try {
      const nextState = await t21Api.stepSimulation({ delta_minutes: cfg.stepMinutes })
      store.simulationState = nextState
      syncAgentStatusesFromState(store, nextState)
      const tasks = nextState.tasks || []
      if (tasks.length > 0 && tasks.every((t) => t.status === 'COMPLETED')) {
        await store.stopSim()
      }
    } catch (err) {
      store.errorMessage = err.message || '自动推演异常已暂停'
      clearAutoStepTimer()
      store.running = false
    } finally {
      autoStepping = false
    }
  }, cfg.intervalMs)
}

export const useSystemStore = defineStore('system', {
  /** 定义全系统共享响应式状态树。 */
  state: () => ({
    loading: false,
    errorMessage: '',
    dataMode: 'real_simulation',
    running: false,
    simSpeed: 1,
    wsStatus: 'disconnected',
    simulationState: {
      simulation_time: 0,
      machines: [],
      orders: [],
      tasks: [],
      materials: [],
      workers: []
    },
    resources: {
      machines: [],
      process_routes: [],
      changeover_rules: [],
      materials: [],
      workers: []
    },
    currentSchedule: null,
    activeParetoPointId: null,
    lastComparison: null,
    agentStatuses: [],
    agentMessages: [],
    eventHistory: [],
    experimentRecords: [],
    resetVersion: 0,
    wsClient: null
  }),

  actions: {
    /** 初始化并连接 WebSocket（幂等防重复建连），自动同步后端推送的快照与重调度对比；给 MainLayout.onMounted 调用。 */
    initWebSocket() {
      if (this.wsClient) return
      this.wsClient = new SimulationWsClient(
        (frame) => {
          if (frame.type === 'state_update' && frame.data) {
            this.simulationState = frame.data
            syncAgentStatusesFromState(this, frame.data)
          } else if (frame.type === 'disturbance_rescheduled' && frame.data) {
            this.lastComparison = frame.data
            this.currentSchedule = frame.data.after_schedule
          }
        },
        (status) => {
          this.wsStatus = status
        }
      )
      this.wsClient.connect()
    },

    /** 切换自动推演倍速（1x/2x/5x）；若当前正在推演，立即按新倍速重建定时器。 */
    setSimSpeed(speed) {
      this.simSpeed = SPEED_CONFIG[speed] ? speed : 1
      if (this.running) {
        startAutoStepper(this)
      }
    },

    /** 拉取全量聚合数据刷新全部视图；给 MainLayout 顶栏按钮及各操作完成后同步调用。 */
    async fetchOverview() {
      this.loading = true
      this.errorMessage = ''
      try {
        const data = await t21Api.getOverview()
        this.dataMode = data.data_mode || 'real_simulation'
        this.running = Boolean(data.running)
        if (data.state) this.simulationState = data.state
        if (data.resources) this.resources = data.resources
        if (data.latest_schedule) this.currentSchedule = data.latest_schedule
        this.agentStatuses = data.agent_statuses || []
        this.agentMessages = data.agent_messages || []
      } catch (err) {
        this.errorMessage = err.message || '加载产线总览失败'
      } finally {
        this.loading = false
      }
    },

    /** 启动仿真（若未排产先自动生成智能方案）并按当前倍速开启自动步进；给 LineMonitorView「启动仿真」按钮调用。 */
    async startSim() {
      this.loading = true
      this.errorMessage = ''
      try {
        clearAutoStepTimer()
        this.simulationState = await t21Api.startSimulation({ seed: 42, step_minutes: 0 })
        this.running = true
        if (!this.currentSchedule && !(this.simulationState.tasks || []).length) {
          this.currentSchedule = await t21Api.runScheduling({
            algorithm: 'GA_CONTRACT_NET',
            seed: 42,
            apply_to_simulation: true
          })
        }
        await this.fetchOverview()
        startAutoStepper(this)
      } catch (err) {
        this.errorMessage = err.message || '启动仿真失败'
        this.running = false
        clearAutoStepTimer()
        throw err
      } finally {
        this.loading = false
      }
    },

    /** 推进指定仿真分钟（若尚未排产则自动先生成智能排程再推进）；给 LineMonitorView「步进」按钮调用。 */
    async stepSim(deltaMinutes = 15) {
      this.loading = true
      this.errorMessage = ''
      try {
        const hasTasks = (this.simulationState.tasks || []).length > 0
        if (!hasTasks && !this.currentSchedule) {
          this.currentSchedule = await t21Api.runScheduling({
            algorithm: 'GA_CONTRACT_NET',
            seed: 42,
            apply_to_simulation: true
          })
        }
        this.simulationState = await t21Api.stepSimulation({ delta_minutes: deltaMinutes })
        syncAgentStatusesFromState(this, this.simulationState)
        await this.fetchOverview()
        return this.simulationState
      } catch (err) {
        this.errorMessage = err.message || '推进仿真失败'
        throw err
      } finally {
        this.loading = false
      }
    },

    /** 停止仿真并清除自动步进定时器；给 LineMonitorView「停止」按钮调用。 */
    async stopSim() {
      this.errorMessage = ''
      try {
        clearAutoStepTimer()
        this.simulationState = await t21Api.stopSimulation()
        this.running = false
        await this.fetchOverview()
      } catch (err) {
        this.errorMessage = err.message || '停止仿真失败'
        throw err
      }
    },

    /** 重置仿真时钟与当前方案状态；给 LineMonitorView「重置仿真」按钮调用。 */
    async resetSim() {
      this.loading = true
      this.errorMessage = ''
      try {
        clearAutoStepTimer()
        this.simulationState = await t21Api.resetSimulation()
        this.running = false
        this.currentSchedule = null
        this.lastComparison = null
        this.activeParetoPointId = null
        this.agentMessages = []
        await this.fetchOverview()
      } catch (err) {
        this.errorMessage = err.message || '重置仿真失败'
        throw err
      } finally {
        this.loading = false
      }
    },

    /** 一键恢复初始基准数据并清空历史方案、扰动与实验缓存；给 MainLayout「恢复初始数据」调用。 */
    async factoryReset() {
      this.loading = true
      this.errorMessage = ''
      try {
        clearAutoStepTimer()
        this.simulationState = await t21Api.factoryResetSimulation()
        this.running = false
        this.currentSchedule = null
        this.lastComparison = null
        this.activeParetoPointId = null
        this.agentMessages = []
        this.eventHistory = []
        this.experimentRecords = []
        await this.fetchOverview()
        this.resetVersion += 1
      } catch (err) {
        this.errorMessage = err.message || '恢复初始数据失败'
        throw err
      } finally {
        this.loading = false
      }
    },

    /** 运行调度算法、更新甘特图与协同日志；给 SchedulingConsoleView.handleRunSchedule 调用。 */
    async runScheduling(algorithm = 'GA_CONTRACT_NET', seed = 42) {
      this.loading = true
      this.errorMessage = ''
      try {
        const result = await t21Api.runScheduling({
          algorithm,
          seed,
          apply_to_simulation: true
        })
        this.currentSchedule = result
        this.activeParetoPointId = null
        await this.fetchOverview()
        return result
      } finally {
        this.loading = false
      }
    },

    /** 实时注入三类扰动事件并保存重调度前后对比；给 SchedulingConsoleView.submitDisturbance 调用。 */
    async injectDisturbance(payload) {
      this.loading = true
      this.errorMessage = ''
      try {
        const comparison = await t21Api.injectEvent(payload)
        this.lastComparison = comparison
        this.currentSchedule = comparison.after_schedule
        this.activeParetoPointId = null
        await this.fetchOverview()
        await this.fetchEvents()
        return comparison
      } finally {
        this.loading = false
      }
    },

    /** 拉取历史扰动事件清单；给 injectDisturbance 完成后刷新事件列表调用。 */
    async fetchEvents() {
      try {
        this.eventHistory = await t21Api.listEvents({ limit: 50 })
      } catch {
        this.eventHistory = []
      }
    },

    /** 查询对比实验记录；给 ExperimentsView 页面加载与刷新调用。 */
    async fetchExperiments(filters = {}) {
      this.experimentRecords = await t21Api.getExperimentResults(filters)
      return this.experimentRecords
    },

    /** 触发后端执行先到先排 vs 智能协同对照实验并刷新结果；给 ExperimentsView「运行对比实验」调用。 */
    async runExperiments(seed = 42) {
      this.loading = true
      try {
        const rows = await t21Api.runExperiments({ seed })
        await this.fetchExperiments()
        return rows
      } finally {
        this.loading = false
      }
    }
  }
})
