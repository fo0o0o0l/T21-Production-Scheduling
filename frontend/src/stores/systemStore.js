// 全局 Pinia 状态仓库：集中维护孪生状态、调度方案、Pareto 方案、重调度对比与 WS 状态
// 调用方：src/layouts/MainLayout.vue 与全部 5 个 views/ 页面。
import { defineStore } from 'pinia'
import { t21Api } from '@/api/t21Api'
import { SimulationWsClient } from '@/api/wsClient'

export const useSystemStore = defineStore('system', {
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

    async startSim() {
      this.simulationState = await t21Api.startSimulation({ seed: 42, step_minutes: 0 })
      this.running = true
      await this.fetchOverview()
    },

    async stepSim(deltaMinutes = 15) {
      this.simulationState = await t21Api.stepSimulation({ delta_minutes: deltaMinutes })
      await this.fetchOverview()
    },

    async stopSim() {
      this.simulationState = await t21Api.stopSimulation()
      this.running = false
      await this.fetchOverview()
    },

    async resetSim() {
      this.simulationState = await t21Api.resetSimulation()
      this.running = false
      this.currentSchedule = null
      this.lastComparison = null
      this.activeParetoPointId = null
      await this.fetchOverview()
    },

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

    async fetchEvents() {
      try {
        this.eventHistory = await t21Api.listEvents({ limit: 50 })
      } catch {
        this.eventHistory = []
      }
    },

    async fetchExperiments(filters = {}) {
      this.experimentRecords = await t21Api.getExperimentResults(filters)
      return this.experimentRecords
    },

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
