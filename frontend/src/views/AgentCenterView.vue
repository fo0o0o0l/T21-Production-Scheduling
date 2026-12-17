<!-- 3. 多智能体协同中心页：实时交互工作流拓扑、单工序竞标 PK 追踪器、角色状态卡片与白话日志
     调用方：src/router/index.js（/agents）。 -->
<template>
  <div>
    <!-- 上区：交互式多智能体实时工作流拓扑 + 分步回放 -->
    <AgentWorkflowCanvas
      :agents="store.agentStatuses"
      :messages="store.agentMessages"
      :machines="store.simulationState.machines"
      :current-schedule="store.currentSchedule"
      :running="store.running"
      :simulation-time="store.simulationState.simulation_time"
      :tasks="store.simulationState.tasks"
      :loading="store.loading"
      @run-negotiation="handleRunNegotiation"
    />

    <!-- 中区：单工序协同全流程追踪（看清某一道工序从下单、核料到多设备竞标中标的完整过程） -->
    <div class="t21-card" style="margin-bottom: 16px">
      <div class="t21-section-title">
        <span>单工序协同全流程追踪（竞标 PK 视图）</span>
        <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap">
          <span style="font-size: 12px; color: #64748b">选择追踪工序：</span>
          <el-select
            v-model="selectedTaskId"
            placeholder="请先发起协同排产"
            filterable
            size="small"
            style="width: 250px"
          >
            <el-option
              v-for="item in negotiatedTaskOptions"
              :key="item.taskId"
              :label="item.label"
              :value="item.taskId"
            />
          </el-select>
        </div>
      </div>

      <el-empty v-if="!negotiatedTaskOptions.length" description="暂无工序竞标轨迹，请点击上方「发起一轮协同排产」" />

      <template v-else-if="taskTrace">
        <!-- 四阶段简要流水卡 -->
        <div class="trace-cards">
          <div class="trace-card">
            <div class="trace-head">① 订单代理提报</div>
            <div v-if="taskTrace.orderReq" class="trace-body">
              <div><strong>订单 {{ taskTrace.orderReq.order_id }}</strong> · 产品 {{ taskTrace.orderReq.product_type }}</div>
              <div class="trace-sub">
                批量 {{ taskTrace.orderReq.quantity }} 件 · 交期第 {{ Number(taskTrace.orderReq.due_time || 0).toFixed(1) }} 分
              </div>
            </div>
            <div v-else class="trace-sub">等待订单提报信息</div>
          </div>

          <div class="trace-card">
            <div class="trace-head">② 物料管家核查</div>
            <div v-if="taskTrace.materialCheck" class="trace-body">
              <div>
                <el-tag size="small" :type="taskTrace.materialCheck.feasible ? 'success' : 'warning'">
                  {{ taskTrace.materialCheck.feasible ? '库存齐套放行' : '需等在途补货' }}
                </el-tag>
              </div>
              <div class="trace-sub">
                最早齐套时刻：第 {{ Number(taskTrace.materialCheck.earliest_available_time || 0).toFixed(1) }} 分
                <span v-if="(taskTrace.materialCheck.material_ids || []).length">
                  （{{ taskTrace.materialCheck.material_ids.join('、') }}）
                </span>
              </div>
            </div>
            <div v-else class="trace-sub">本工序暂无需额外物料核查记录</div>
          </div>

          <div class="trace-card">
            <div class="trace-head">③ 招标与中标结论</div>
            <div v-if="taskTrace.winner" class="trace-body">
              <div>
                <el-tag size="small" type="success" effect="dark">中标：{{ taskTrace.winner.machine_id }}</el-tag>
              </div>
              <div class="trace-sub">
                计划时段：第 {{ Number(taskTrace.winner.start_time || 0).toFixed(1) }} ~
                {{ Number(taskTrace.winner.end_time || 0).toFixed(1) }} 分
                <span v-if="(taskTrace.winner.worker_ids || []).length">
                  · 操作员 {{ taskTrace.winner.worker_ids.join('、') }}
                </span>
              </div>
            </div>
            <div v-else class="trace-sub">暂未匹配到中标结果</div>
          </div>
        </div>

        <!-- 兼容设备代理竞标 PK 明细表 -->
        <el-table :data="taskTrace.bids" size="small" border stripe>
          <el-table-column prop="machineId" label="竞标设备代理" width="140">
            <template #default="{ row }">{{ formatAgentName(row.sender) }}</template>
          </el-table-column>
          <el-table-column label="可行性" width="95">
            <template #default="{ row }">
              <el-tag size="small" :type="row.feasible ? 'success' : 'danger'">
                {{ row.feasible ? '可承接' : '不可行' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="预计开工 ~ 完工" width="175">
            <template #default="{ row }">
              {{ Number(row.startTime).toFixed(1) }} ~ {{ Number(row.endTime).toFixed(1) }} 分
            </template>
          </el-table-column>
          <el-table-column label="预计换型" width="100">
            <template #default="{ row }">{{ Number(row.setupTime).toFixed(1) }} 分</template>
          </el-table-column>
          <el-table-column label="投标综合分" width="110">
            <template #default="{ row }">
              <strong>{{ Number(row.bidScore).toFixed(1) }}</strong>
            </template>
          </el-table-column>
          <el-table-column label="竞标结果与说明" min-width="200">
            <template #default="{ row }">
              <el-tag v-if="row.awarded" size="small" type="success" effect="dark" style="margin-right: 6px">中标派单</el-tag>
              <el-tag v-else size="small" type="info" style="margin-right: 6px">未中标</el-tag>
              <span style="font-size: 12px; color: #64748b">{{ row.reason || '参与综合寻优对比' }}</span>
            </template>
          </el-table-column>
        </el-table>
      </template>

      <!-- 若发生过扰动重调度，顺便展示异常告警与重协商闭环摘要 -->
      <div v-if="disturbanceAlertLogs.length" class="alert-box">
        <div class="alert-box-title">异常告警与重调度协同闭环（最近 {{ disturbanceAlertLogs.length }} 条）</div>
        <div v-for="m in disturbanceAlertLogs" :key="m.message_id" class="alert-box-item">
          <el-tag size="small" :type="msgTagType(m.message_type)" style="margin-right: 8px">
            {{ formatMessageType(m.message_type) }}
          </el-tag>
          <span>[t={{ Number(m.simulation_time || 0).toFixed(1) }}分] {{ formatAgentName(m.sender) }} → {{ formatAgentName(m.receiver) }}：{{ formatMessageContent(m) }}</span>
        </div>
      </div>
    </div>

    <!-- 下区：标签页切换「智能体角色状态」与「全部协商日志」 -->
    <div class="t21-card">
      <el-tabs v-model="activeTab">
        <el-tab-pane :label="`智能体角色状态总览（${store.agentStatuses.length} 个）`" name="agents">
          <div class="agent-grid">
            <div v-for="a in coreAndDeviceAgents" :key="a.agent_id" class="agent-card">
              <div class="agent-head">
                <strong>{{ formatAgentName(a.agent_id) }}</strong>
                <el-tag size="small" :type="roleColor(a.role)">{{ formatAgentRole(a.role) }}</el-tag>
              </div>
              <div class="agent-meta">
                <span>状态：</span>
                <el-tag size="small" :type="statusColor(a.status)" effect="light">{{ formatAgentStatus(a.status) }}</el-tag>
                <span style="margin-left: 8px">活跃时钟：{{ Number(a.last_active_time || 0).toFixed(1) }} 分</span>
              </div>
              <div class="agent-summary">{{ formatAgentSummary(a) }}</div>
            </div>
          </div>

          <div v-if="orderAgents.length" style="margin-top: 14px; border-top: 1px dashed #e2e8f0; padding-top: 12px">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px">
              <span style="font-size: 13px; font-weight: 600; color: #334155">
                客户订单代理（{{ orderAgents.length }} 个订单正在参与排产竞标）
              </span>
              <el-button size="small" text type="primary" @click="showOrderAgents = !showOrderAgents">
                {{ showOrderAgents ? '收起订单代理' : '展开查看全部订单代理' }}
              </el-button>
            </div>
            <div v-if="showOrderAgents" class="agent-grid">
              <div v-for="a in orderAgents" :key="a.agent_id" class="agent-card">
                <div class="agent-head">
                  <strong>{{ formatAgentName(a.agent_id) }}</strong>
                  <el-tag size="small" :type="statusColor(a.status)">{{ formatAgentStatus(a.status) }}</el-tag>
                </div>
                <div class="agent-meta">活跃时钟：{{ Number(a.last_active_time || 0).toFixed(1) }} 分</div>
                <div class="agent-summary">{{ a.summary }}</div>
              </div>
            </div>
          </div>
        </el-tab-pane>

        <el-tab-pane :label="`全部协商报文明细（${filteredMessages.length} 条）`" name="logs">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px; flex-wrap: wrap; gap: 8px">
            <span style="font-size: 13px; color: #475569">按协商动作筛选全部通信报文（已翻译为中文说明）</span>
            <el-radio-group v-model="typeFilter" size="small">
              <el-radio-button label="">全部</el-radio-button>
              <el-radio-button label="CFP">发起招标</el-radio-button>
              <el-radio-button label="PROPOSE">设备报价</el-radio-button>
              <el-radio-button label="ACCEPT">中标派单</el-radio-button>
              <el-radio-button label="REJECT">未中标</el-radio-button>
              <el-radio-button label="INFORM">同步广播</el-radio-button>
              <el-radio-button label="FAILURE">异常告警</el-radio-button>
            </el-radio-group>
          </div>
          <el-empty v-if="!filteredMessages.length" description="暂无对应筛选条件下的协商报文" />
          <el-table v-else :data="filteredMessages" size="small" border stripe max-height="400">
            <el-table-column prop="simulation_time" label="仿真时刻" width="85">
              <template #default="{ row }">{{ Number(row.simulation_time || 0).toFixed(1) }} 分</template>
            </el-table-column>
            <el-table-column label="协商动作" width="95">
              <template #default="{ row }">
                <el-tag size="small" :type="msgTagType(row.message_type)">{{ formatMessageType(row.message_type) }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="发起方" width="135">
              <template #default="{ row }">{{ formatAgentName(row.sender) }}</template>
            </el-table-column>
            <el-table-column label="接收方" width="135">
              <template #default="{ row }">{{ formatAgentName(row.receiver) }}</template>
            </el-table-column>
            <el-table-column prop="task_id" label="涉及工序" width="95">
              <template #default="{ row }">{{ row.task_id || '全线通知' }}</template>
            </el-table-column>
            <el-table-column label="协商内容说明（白话版）" min-width="280">
              <template #default="{ row }">{{ formatMessageContent(row) }}</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import AgentWorkflowCanvas from '@/components/AgentWorkflowCanvas.vue'
import { useSystemStore } from '@/stores/systemStore'
import {
  formatAgentName,
  formatAgentRole,
  formatAgentStatus,
  formatAgentSummary,
  formatMessageContent,
  formatMessageType,
  formatProcess
} from '@/utils/labels'

const store = useSystemStore()
const activeTab = ref('agents')
const typeFilter = ref('')
const showOrderAgents = ref(false)
const selectedTaskId = ref('')

// 从协商记录中提取可追踪的单工序选项（按出现顺序去重）
const negotiatedTaskOptions = computed(() => {
  const seen = new Map()
  for (const m of store.agentMessages || []) {
    if (!m.task_id || (m.message_type !== 'CFP' && m.message_type !== 'PROPOSE')) continue
    if (!seen.has(m.task_id)) {
      const p = m.payload || {}
      const prod = p.product_type ? `产品 ${p.product_type}` : ''
      const proc = p.process_id ? formatProcess(p.process_id) : ''
      const suffix = [prod, proc].filter(Boolean).join(' · ')
      seen.set(m.task_id, {
        taskId: m.task_id,
        label: suffix ? `${m.task_id}（${suffix}）` : m.task_id
      })
    }
  }
  return Array.from(seen.values())
})

// 报文更新时默认选中第一条有竞标记录的工序
watch(
  negotiatedTaskOptions,
  (opts) => {
    if (!opts.length) {
      selectedTaskId.value = ''
    } else if (!opts.some((o) => o.taskId === selectedTaskId.value)) {
      selectedTaskId.value = opts[0].taskId
    }
  },
  { immediate: true }
)

// 聚合选中工序的订单提报、物料核查、竞标报价与中标结论
const taskTrace = computed(() => {
  const tid = selectedTaskId.value
  if (!tid) return null
  const orderId = tid.split('-')[0]
  const msgs = store.agentMessages || []

  let orderReq = null
  let materialCheck = null
  let winner = null
  const bids = []

  for (const m of msgs) {
    const p = m.payload || {}
    if (p.stage === 'ORDER_REQUEST' && (p.order_id === orderId || m.task_id === tid)) {
      orderReq = p
    }
    if (p.stage === 'MATERIAL_CHECK' && (p.order_id === orderId || m.task_id === tid)) {
      materialCheck = p
    }
    if (m.task_id === tid && m.message_type === 'ACCEPT') {
      winner = p
    }
    if (m.task_id === tid && m.message_type === 'PROPOSE') {
      bids.push({
        sender: m.sender,
        machineId: p.machine_id || m.sender.replace('AGENT_DEVICE_', ''),
        feasible: p.feasible !== false,
        startTime: p.estimated_start_time ?? 0,
        endTime: p.estimated_end_time ?? 0,
        setupTime: p.estimated_setup_time ?? 0,
        bidScore: p.bid_score ?? 0,
        reason: p.reason || '',
        awarded: false
      })
    }
  }

  // 若订单提报报文未命中，兜底从当前订单列表补充基本信息
  if (!orderReq) {
    const o = (store.simulationState.orders || []).find((item) => item.order_id === orderId)
    if (o) orderReq = o
  }

  const winnerMid = winner?.machine_id
  for (const b of bids) {
    b.awarded = Boolean(winnerMid && b.machineId === winnerMid)
  }
  bids.sort((a, b) => Number(b.awarded) - Number(a.awarded) || b.bidScore - a.bidScore)

  return { orderReq, materialCheck, winner, bids }
})

// 提取异常告警与重调度完成闭环报文
const disturbanceAlertLogs = computed(() =>
  (store.agentMessages || [])
    .filter((m) => m.message_type === 'FAILURE' || m.payload?.stage === 'URGENT_ORDER_INSERT' || m.payload?.stage === 'RESCHEDULE_COMPLETE')
    .slice(-6)
)

const coreAndDeviceAgents = computed(() => {
  const rank = { SCHEDULER: 1, MATERIAL: 2, DEVICE: 3 }
  return (store.agentStatuses || [])
    .filter((a) => a.role !== 'ORDER')
    .slice()
    .sort((a, b) => (rank[a.role] || 9) - (rank[b.role] || 9))
})

const orderAgents = computed(() => (store.agentStatuses || []).filter((a) => a.role === 'ORDER'))

const filteredMessages = computed(() => {
  const list = store.agentMessages || []
  if (!typeFilter.value) return list
  return list.filter((m) => m.message_type === typeFilter.value)
})

async function handleRunNegotiation() {
  try {
    const res = await store.runScheduling('GA_CONTRACT_NET', 42)
    ElMessage.success(`协同排产完成：生成方案 ${res.schedule_id}，工作流轨迹已更新`)
  } catch (err) {
    ElMessage.error(err.message || '发起协同排产失败')
  }
}

function roleColor(role) {
  if (role === 'SCHEDULER') return 'primary'
  if (role === 'MATERIAL') return 'warning'
  if (role === 'DEVICE') return 'success'
  return 'info'
}

function statusColor(status) {
  if (status === 'ACTIVE' || status === 'BUSY' || status === 'PROCESSING' || status === 'COMPLETED') return 'success'
  if (status === 'DOWN' || status === 'FAULT') return 'danger'
  return 'info'
}

function msgTagType(type) {
  if (type === 'ACCEPT' || type === 'INFORM') return 'success'
  if (type === 'REJECT' || type === 'FAILURE') return 'danger'
  if (type === 'PROPOSE') return 'warning'
  return 'primary'
}
</script>

<style scoped>
.trace-cards {
  display: grid;
  grid-template-columns: repeat(3, minmax(180px, 1fr));
  gap: 12px;
  margin-bottom: 12px;
}

.trace-card {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 10px 12px;
}

.trace-head {
  font-size: 12px;
  font-weight: 700;
  color: #2563eb;
  margin-bottom: 6px;
}

.trace-body {
  font-size: 13px;
  color: #0f172a;
}

.trace-sub {
  font-size: 12px;
  color: #64748b;
  margin-top: 4px;
}

.alert-box {
  margin-top: 14px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #fef2f2;
  border: 1px solid #fecaca;
}

.alert-box-title {
  font-size: 13px;
  font-weight: 700;
  color: #991b1b;
  margin-bottom: 6px;
}

.alert-box-item {
  font-size: 12px;
  color: #7f1d1d;
  padding: 3px 0;
}

.agent-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
  gap: 10px;
}

.agent-card {
  border: 1px solid var(--t21-border);
  border-radius: 8px;
  padding: 10px 12px;
  background: #f8fafc;
}

.agent-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
  font-size: 13px;
}

.agent-meta {
  font-size: 12px;
  color: #475569;
  display: flex;
  align-items: center;
}

.agent-summary {
  font-size: 12px;
  color: #64748b;
  margin-top: 6px;
}
</style>
