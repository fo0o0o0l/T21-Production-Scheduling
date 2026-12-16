<!-- 1. 产线数字孪生监控页：控制仿真推进、实时监控 8+ 台设备、物料补货与人员状态
     调用方：src/router/index.js（/monitor）。 -->
<template>
  <div>
    <!-- 仿真控制栏：启动、+15 分钟步进、停止与重置 -->
    <div class="t21-card" style="margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px">
      <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap">
        <span style="font-weight: 700">仿真控制台</span>
        <el-tag :type="store.running ? 'success' : 'info'">{{ store.running ? '自动推演中' : '已暂停' }}</el-tag>
        <span style="color: #475569">当前时钟：<b>{{ store.simulationState.simulation_time.toFixed(1) }}</b> 分钟</span>
        <span v-if="!tasks.length" style="font-size: 12px; color: #64748b">（提示：点击「启动仿真」将自动生成智能排程并推进）</span>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button type="primary" @click="store.startSim">启动仿真</el-button>
        <el-button type="success" plain @click="store.stepSim(15)">步进 +15 分钟</el-button>
        <el-button type="warning" plain @click="store.stopSim">停止</el-button>
        <el-button type="danger" plain @click="store.resetSim">重置</el-button>
      </div>
    </div>

    <!-- 产线核心指标概览（设备运行数、故障数、订单完成数、排产任务数） -->
    <div class="t21-kpi-grid">
      <div class="t21-kpi-card">
        <div class="t21-kpi-label">设备总数 / 运行中</div>
        <div class="t21-kpi-value">{{ machines.length }} / {{ busyCount }}</div>
      </div>
      <div class="t21-kpi-card">
        <div class="t21-kpi-label">故障设备数</div>
        <div class="t21-kpi-value" :style="{ color: downCount > 0 ? '#dc2626' : '#059669' }">{{ downCount }}</div>
      </div>
      <div class="t21-kpi-card">
        <div class="t21-kpi-label">订单总数 / 已完成</div>
        <div class="t21-kpi-value">{{ orders.length }} / {{ completedOrders }}</div>
      </div>
      <div class="t21-kpi-card">
        <div class="t21-kpi-label">已排任务总数</div>
        <div class="t21-kpi-value">{{ tasks.length }}</div>
      </div>
    </div>

    <!-- 8+ 台设备实时数字孪生状态卡片矩阵 -->
    <div class="t21-card" style="margin-bottom: 16px">
      <h3 class="t21-section-title">设备孪生实时状态（≥8 台设备，3 道工序）</h3>
      <div class="machine-grid">
        <div v-for="m in machines" :key="m.machine_id" class="machine-card" :class="`status-${m.status}`">
          <div class="machine-head">
            <strong>{{ m.machine_id }} · {{ formatMachineType(m.machine_type) }}</strong>
            <el-tag size="small" :type="statusTagType(m.status)">{{ formatMachineStatus(m.status) }}</el-tag>
          </div>
          <div class="machine-meta">支持工序：{{ formatProcessList(m.process_ids) }}</div>
          <div class="machine-meta">当前产品：{{ m.current_product_type ? `产品 ${m.current_product_type}` : '空闲待命' }} | 加工任务：{{ m.current_task_id || '-' }}</div>
          <div v-if="m.unavailable_windows?.length" class="machine-fault">
            停机时间窗：{{ m.unavailable_windows.map((w) => `${w.start_time}~${w.end_time}分`).join('，') }}
          </div>
        </div>
      </div>
    </div>

    <!-- 物料补货时间窗与人员技能状态双栏表格 -->
    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 16px">
      <div class="t21-card">
        <h3 class="t21-section-title">物料库存与在途补货窗</h3>
        <el-table :data="store.simulationState.materials" size="small" border>
          <el-table-column prop="material_id" label="物料 ID" width="95" />
          <el-table-column prop="material_name" label="名称" min-width="130" />
          <el-table-column prop="stock_quantity" label="当前库存" width="90" />
          <el-table-column label="在途补货计划" min-width="150">
            <template #default="{ row }">
              {{ (row.replenishments || []).map((r) => `t=${r.arrival_time} (+${r.quantity})`).join('；') || '无' }}
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div class="t21-card">
        <h3 class="t21-section-title">产线人员资源与技能矩阵</h3>
        <el-table :data="store.simulationState.workers" size="small" border>
          <el-table-column prop="worker_id" label="人员 ID" width="85" />
          <el-table-column prop="worker_name" label="姓名" width="75" />
          <el-table-column label="掌握技能" min-width="150">
            <template #default="{ row }">{{ (row.skill_types || []).map(formatSkill).join('、') }}</template>
          </el-table-column>
          <el-table-column label="当前状态" width="95">
            <template #default="{ row }">{{ formatWorkerStatus(row.status) }}</template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useSystemStore } from '@/stores/systemStore'
import {
  formatMachineStatus,
  formatMachineType,
  formatProcessList,
  formatSkill,
  formatWorkerStatus
} from '@/utils/labels'

const store = useSystemStore()

// 从全局 Pinia Store 派生计算设备、订单、任务与各状态统计数；供本页 KPI 与卡片绑定
const machines = computed(() => store.simulationState.machines || [])
const orders = computed(() => store.simulationState.orders || [])
const tasks = computed(() => store.simulationState.tasks || [])
const busyCount = computed(() => machines.value.filter((m) => m.status === 'BUSY').length)
const downCount = computed(() => machines.value.filter((m) => m.status === 'DOWN').length)
const completedOrders = computed(() => orders.value.filter((o) => o.status === 'COMPLETED').length)

/** 将设备状态枚举映射为 Element Plus Tag 颜色类型；供设备卡片徽章绑定调用。 */
function statusTagType(status) {
  if (status === 'BUSY') return 'success'
  if (status === 'DOWN') return 'danger'
  if (status === 'MAINTENANCE') return 'warning'
  return 'info'
}
</script>

<style scoped>
.machine-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
  gap: 12px;
}

.machine-card {
  border: 1px solid var(--t21-border);
  border-radius: 8px;
  padding: 12px;
  background: #f8fafc;
}

.machine-card.status-BUSY {
  border-left: 4px solid #10b981;
}

.machine-card.status-DOWN {
  border-left: 4px solid #ef4444;
  background: #fef2f2;
}

.machine-card.status-IDLE {
  border-left: 4px solid #64748b;
}

.machine-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 6px;
}

.machine-meta {
  font-size: 12px;
  color: #475569;
  line-height: 1.6;
}

.machine-fault {
  margin-top: 4px;
  font-size: 12px;
  color: #dc2626;
  font-weight: 600;
}
</style>
