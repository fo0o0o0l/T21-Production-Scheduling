<!-- 3. 多智能体协同中心页：用通俗中文流程图、分组角色卡片与人话版协商记录展示合同网过程
     调用方：src/router/index.js（/agents）。 -->
<template>
  <div>
    <!-- 顶部通俗流程说明栏：4 步看懂多智能体如何协作派工 -->
    <div class="t21-card" style="margin-bottom: 16px">
      <div class="t21-section-title">
        <span>多智能体合同网协同工作流程</span>
        <el-tag type="primary" effect="plain">共 {{ store.agentStatuses.length }} 个在线智能体</el-tag>
      </div>
      <div class="flow-steps">
        <div class="flow-step">
          <div class="flow-num">1</div>
          <div>
            <div class="flow-title">调度中枢发起招标</div>
            <div class="flow-desc">面向具备工序能力的设备广播工单需求</div>
          </div>
        </div>
        <div class="flow-arrow">→</div>
        <div class="flow-step">
          <div class="flow-num">2</div>
          <div>
            <div class="flow-title">设备代理各自报价</div>
            <div class="flow-desc">评估换型、故障窗与工人空闲，回报报价</div>
          </div>
        </div>
        <div class="flow-arrow">→</div>
        <div class="flow-step">
          <div class="flow-num">3</div>
          <div>
            <div class="flow-title">中枢择优中标派单</div>
            <div class="flow-desc">联合多目标算法选出最优机台并确认中标</div>
          </div>
        </div>
        <div class="flow-arrow">→</div>
        <div class="flow-step">
          <div class="flow-num">4</div>
          <div>
            <div class="flow-title">全线广播同步执行</div>
            <div class="flow-desc">物料管家同步核查齐套，产线按计划推进</div>
          </div>
        </div>
      </div>
    </div>

    <!-- 中枢与设备智能体分组卡片 -->
    <div class="t21-card" style="margin-bottom: 16px">
      <div class="t21-section-title">
        <span>核心中枢与产线设备代理（{{ coreAndDeviceAgents.length }} 个）</span>
      </div>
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

      <!-- 订单代理可折叠查看，避免卡片过多干扰主视线 -->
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
    </div>

    <!-- 下半区：通俗易懂的中文协商记录时间轴 -->
    <div class="t21-card">
      <div class="t21-section-title">
        <span>智能体协商记录明细（共 {{ filteredMessages.length }} 条）</span>
        <div style="display: flex; gap: 6px; flex-wrap: wrap">
          <el-radio-group v-model="typeFilter" size="small">
            <el-radio-button label="">全部</el-radio-button>
            <el-radio-button label="CFP">发起招标</el-radio-button>
            <el-radio-button label="PROPOSE">设备报价</el-radio-button>
            <el-radio-button label="ACCEPT">中标派单</el-radio-button>
            <el-radio-button label="REJECT">未中标</el-radio-button>
            <el-radio-button label="INFORM">结果广播</el-radio-button>
          </el-radio-group>
        </div>
      </div>
      <el-empty v-if="!filteredMessages.length" description="暂无协商记录，请先在「智能调度」页执行一次排程" />
      <el-table v-else :data="filteredMessages" size="small" border stripe max-height="400">
        <el-table-column prop="simulation_time" label="仿真时刻" width="85">
          <template #default="{ row }">{{ Number(row.simulation_time || 0).toFixed(1) }} 分</template>
        </el-table-column>
        <el-table-column label="协商动作" width="95">
          <template #default="{ row }">
            <el-tag size="small" :type="msgTagType(row.message_type)">{{ formatMessageType(row.message_type) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="发起方" width="130">
          <template #default="{ row }">{{ formatAgentName(row.sender) }}</template>
        </el-table-column>
        <el-table-column label="接收方" width="130">
          <template #default="{ row }">{{ formatAgentName(row.receiver) }}</template>
        </el-table-column>
        <el-table-column prop="task_id" label="涉及工序" width="95">
          <template #default="{ row }">{{ row.task_id || '全线通知' }}</template>
        </el-table-column>
        <el-table-column label="协商内容说明（白话版）" min-width="280">
          <template #default="{ row }">{{ formatMessageContent(row) }}</template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useSystemStore } from '@/stores/systemStore'
import {
  formatAgentName,
  formatAgentRole,
  formatAgentStatus,
  formatAgentSummary,
  formatMessageContent,
  formatMessageType
} from '@/utils/labels'

const store = useSystemStore()
const typeFilter = ref('')
const showOrderAgents = ref(false)

// 核心中枢与设备代理优先展示在上方
const coreAndDeviceAgents = computed(() => {
  const rank = { SCHEDULER: 1, MATERIAL: 2, DEVICE: 3 }
  return (store.agentStatuses || [])
    .filter((a) => a.role !== 'ORDER')
    .slice()
    .sort((a, b) => (rank[a.role] || 9) - (rank[b.role] || 9))
})

// 订单代理单独归纳，支持展开/收起
const orderAgents = computed(() => (store.agentStatuses || []).filter((a) => a.role === 'ORDER'))

// 按选中的协商动作筛选消息日志
const filteredMessages = computed(() => {
  const list = store.agentMessages || []
  if (!typeFilter.value) return list
  return list.filter((m) => m.message_type === typeFilter.value)
})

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
.flow-steps {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.flow-step {
  flex: 1;
  min-width: 190px;
  display: flex;
  align-items: center;
  gap: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 10px 12px;
}

.flow-num {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: #2563eb;
  color: #fff;
  font-weight: 700;
  font-size: 13px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.flow-title {
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
}

.flow-desc {
  font-size: 12px;
  color: #64748b;
  margin-top: 2px;
}

.flow-arrow {
  font-size: 18px;
  font-weight: 700;
  color: #94a3b8;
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
