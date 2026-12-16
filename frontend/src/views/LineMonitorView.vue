<!-- 1. 产线数字孪生监控页：控制仿真推进与倍速、展示总进度条、实时甘特图、设备矩阵与人员彩色状态
     调用方：src/router/index.js（/monitor）。 -->
<template>
  <div>
    <!-- 仿真控制栏：倍速切换 + 启动、+15 分钟步进、停止与重置 -->
    <div class="t21-card" style="margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px">
      <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap">
        <span style="font-weight: 700">仿真控制台</span>
        <el-tag :type="store.running ? 'success' : 'info'">{{ store.running ? '自动推演中' : '已暂停' }}</el-tag>
        <span style="color: #475569">当前时钟：<b>{{ store.simulationState.simulation_time.toFixed(1) }}</b> 分钟</span>
        <span v-if="!tasks.length" style="font-size: 12px; color: #64748b">（提示：点「启动仿真」或「步进 +15 分钟」将自动排产并推进）</span>
      </div>
      <div style="display: flex; gap: 8px; align-items: center; flex-wrap: wrap">
        <el-radio-group :model-value="store.simSpeed" size="small" @change="store.setSimSpeed">
          <el-radio-button :label="1">1x</el-radio-button>
          <el-radio-button :label="2">2x</el-radio-button>
          <el-radio-button :label="5">5x</el-radio-button>
        </el-radio-group>
        <el-button type="primary" :loading="store.loading" @click="handleStart">启动仿真</el-button>
        <el-button type="success" plain :loading="store.loading" @click="handleStep(15)">步进 +15 分钟</el-button>
        <el-button type="warning" plain @click="handleStop">停止</el-button>
        <el-button type="danger" plain :loading="store.loading" @click="handleReset">重置仿真</el-button>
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
        <div class="t21-kpi-label">在岗人员 / 正在操作</div>
        <div class="t21-kpi-value" style="color: #059669">{{ workers.length }} / {{ busyWorkerCount }}</div>
      </div>
    </div>

    <!-- 产线实时推进总进度条（工序完工占比 + 仿真时钟进度） -->
    <div class="t21-card" style="margin-bottom: 16px">
      <div class="progress-grid">
        <div>
          <div class="progress-label">
            <span>工序完工进度</span>
            <span>{{ completedTaskCount }} / {{ tasks.length }} 道（{{ taskProgressPct }}%）</span>
          </div>
          <el-progress :percentage="taskProgressPct" :stroke-width="10" status="success" />
        </div>
        <div>
          <div class="progress-label">
            <span>仿真时钟推进</span>
            <span>{{ store.simulationState.simulation_time.toFixed(1) }} / {{ plannedHorizon.toFixed(1) }} 分钟</span>
          </div>
          <el-progress :percentage="timeProgressPct" :stroke-width="10" />
        </div>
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

    <!-- 实时产线甘特图（蓝线实时标记当前仿真时钟位置） -->
    <div class="t21-card" style="margin-bottom: 16px">
      <div class="t21-section-title">
        <span>产线实时执行甘特图</span>
        <span style="font-size: 12px; color: #64748b">蓝色竖线为当前仿真时钟，随推演实时向右扫描</span>
      </div>
      <el-empty v-if="!ganttTasks.length" description="暂未生成排程方案，点击上方「启动仿真」或「步进 +15 分钟」即可自动排产并开始推演" />
      <GanttChart
        v-else
        :tasks="ganttTasks"
        :machines="machines"
        :current-time="store.simulationState.simulation_time"
        :disturbance-time="store.lastComparison?.event?.event_time ?? null"
        :height="260"
      />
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
        <h3 class="t21-section-title">产线人员资源与实时状态</h3>
        <el-table :data="workers" size="small" border>
          <el-table-column prop="worker_id" label="人员 ID" width="85" />
          <el-table-column prop="worker_name" label="姓名" width="75" />
          <el-table-column label="掌握技能" min-width="145">
            <template #default="{ row }">{{ (row.skill_types || []).map(formatSkill).join('、') }}</template>
          </el-table-column>
          <el-table-column label="当前状态" width="105" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="workerTagType(row.status)" :effect="row.status === 'BUSY' ? 'dark' : 'light'">
                {{ formatWorkerStatus(row.status) }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { ElMessage } from 'element-plus'
import GanttChart from '@/components/GanttChart.vue'
import { useSystemStore } from '@/stores/systemStore'
import {
  formatMachineStatus,
  formatMachineType,
  formatProcessList,
  formatSkill,
  formatWorkerStatus
} from '@/utils/labels'

const store = useSystemStore()

const machines = computed(() => store.simulationState.machines || [])
const orders = computed(() => store.simulationState.orders || [])
const tasks = computed(() => store.simulationState.tasks || [])
const workers = computed(() => store.simulationState.workers || [])
const ganttTasks = computed(() => (tasks.value.length ? tasks.value : store.currentSchedule?.tasks || []))

const busyCount = computed(() => machines.value.filter((m) => m.status === 'BUSY').length)
const downCount = computed(() => machines.value.filter((m) => m.status === 'DOWN').length)
const completedOrders = computed(() => orders.value.filter((o) => o.status === 'COMPLETED').length)
const busyWorkerCount = computed(() => workers.value.filter((w) => w.status === 'BUSY').length)
const completedTaskCount = computed(() => tasks.value.filter((t) => t.status === 'COMPLETED').length)

// 工序完成百分比（0~100）
const taskProgressPct = computed(() => {
  if (!tasks.value.length) return 0
  return Math.round((completedTaskCount.value / tasks.value.length) * 100)
})

// 当前排程预计最大完工时刻（分母）
const plannedHorizon = computed(() => {
  const maxEnd = Math.max(0, ...ganttTasks.value.map((t) => Number(t.end_time || 0)))
  return maxEnd > 0 ? maxEnd : 100
})

// 仿真时钟相对总工期的推进百分比
const timeProgressPct = computed(() => {
  const now = Number(store.simulationState.simulation_time || 0)
  return Math.min(100, Math.round((now / plannedHorizon.value) * 100))
})

function statusTagType(status) {
  if (status === 'BUSY') return 'success'
  if (status === 'DOWN') return 'danger'
  if (status === 'MAINTENANCE') return 'warning'
  return 'info'
}

/** 用颜色鲜明区分产线人员操作状态：正在操作=绿色实心，在岗空闲=蓝色浅底，未当班=橙色提醒。 */
function workerTagType(status) {
  if (status === 'BUSY') return 'success'
  if (status === 'OFF_DUTY') return 'warning'
  return 'primary'
}

async function handleStart() {
  try {
    await store.startSim()
    ElMessage.success('仿真已启动并自动推演中')
  } catch (err) {
    ElMessage.error(err.message || '启动仿真失败')
  }
}

async function handleStep(minutes) {
  try {
    const state = await store.stepSim(minutes)
    ElMessage.success(`已步进至第 ${Number(state.simulation_time).toFixed(1)} 分钟`)
  } catch (err) {
    ElMessage.error(err.message || '步进仿真失败')
  }
}

async function handleStop() {
  try {
    await store.stopSim()
    ElMessage.info('仿真已暂停')
  } catch (err) {
    ElMessage.error(err.message || '停止仿真失败')
  }
}

async function handleReset() {
  try {
    await store.resetSim()
    ElMessage.success('仿真时钟与产线现场已重置归零')
  } catch (err) {
    ElMessage.error(err.message || '重置仿真失败')
  }
}
</script>

<style scoped>
.progress-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 20px;
}

.progress-label {
  display: flex;
  justify-content: space-between;
  font-size: 13px;
  font-weight: 600;
  color: #334155;
  margin-bottom: 6px;
}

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
