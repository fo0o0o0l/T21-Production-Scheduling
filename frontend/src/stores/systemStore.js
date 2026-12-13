// 全局 Pinia 状态仓库（useSystemStore）：跨页面共享孪生快照、调度方案、Pareto 预览、重调度对比与 WS 状态
// 调用方：MainLayout.vue 与全部 5 个 views/*.vue 页面。
import { defineStore } from 'pinia'
import { t21Api } from '@/api/t21Api'
import { SimulationWsClient } from '@/api/wsClient'

export const useSystemStore = defineStore('system', {
  /** 定义全系统共享响应式状态树。 */
  state: () => ({
    loading: false,
    errorMessage: '',
    dataMode: 'adapter_preview',
    running: false,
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

    /** 拉取全量聚合数据刷新全部视图；给 MainLayout 顶栏按钮及各操作完成后同步调用。 */
    async fetchOverview() {
      this.loading = true
      this.errorMessage = ''
      try {
        const data = await t21Api.getOverview()
        this.dataMode = data.data_mode || 'adapter_preview'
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

    /** 启动仿真并刷新总览；给 LineMonitorView「启动仿真」按钮调用。 */
    async startSim() {
      this.simulationState = await t21Api.startSimulation({ seed: 42, step_minutes: 0 })
      this.running = true
      await this.fetchOverview()
    },

    /** 推进指定仿真分钟并刷新总览；给 LineMonitorView「步进」按钮调用。 */
    async stepSim(deltaMinutes = 15) {
      this.simulationState = await t21Api.stepSimulation({ delta_minutes: deltaMinutes })
      await this.fetchOverview()
    },

    /** 停止仿真并刷新总览；给 LineMonitorView「停止」按钮调用。 */
    async stopSim() {
      this.simulationState = await t21Api.stopSimulation()
      this.running = false
      await this.fetchOverview()
    },

    /** 重置仿真时钟与当前方案状态；给 LineMonitorView「重置」按钮调用。 */
    async resetSim() {
      this.simulationState = await t21Api.resetSimulation()
      this.running = false
      this.currentSchedule = null
      this.lastComparison = null
      this.activeParetoPointId = null
      await this.fetchOverview()
    },

    /** 运行调度算法、更新甘特图与 Agent 日志；给 SchedulingConsoleView.handleRunSchedule 调用。 */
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
        // 每次重新排程后清除旧的 Pareto 预览选中态，保证默认展示最优方案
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

    /** 触发后端执行 FIFO vs GA 对照实验并刷新结果；给 ExperimentsView「运行对比实验」调用。 */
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
