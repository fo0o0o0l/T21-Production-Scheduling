<!-- 扰动重调度前后对比面板（展示真实墙钟耗时 <=5s、指标前后变化卡片与变动任务明细）
     调用方：SchedulingConsoleView.vue。 -->
<template>
  <div v-if="comparison" class="t21-card" style="margin-top: 16px">
    <!-- 面板头部：展示事件编号、真实墙钟耗时 <=5s 达标徽章及受影响任务总数 -->
    <div class="t21-section-title">
      <span>重调度前后对比报告（事件 {{ comparison.event.event_id }} · {{ eventLabel }}）</span>
      <div style="display: flex; gap: 8px; align-items: center">
        <el-tag :type="comparison.reschedule_seconds <= 5 ? 'success' : 'danger'" effect="dark">
          真实墙钟耗时：{{ comparison.reschedule_seconds.toFixed(3) }} s（目标 ≤ 5.0 s）
        </el-tag>
        <el-tag type="info">受影响/变动任务：{{ comparison.affected_task_ids.length }} 项</el-tag>
      </div>
    </div>

    <!-- 核心指标前后变化 4 联对比卡 -->
    <div class="t21-kpi-grid">
      <div class="t21-kpi-card">
        <div class="t21-kpi-label">按期交付率（前 → 后）</div>
        <div class="t21-kpi-value">
          {{ comparison.before_metrics.on_time_delivery_rate }}% → {{ comparison.after_metrics.on_time_delivery_rate }}%
        </div>
        <div :class="diffClass(comparison.delta_metrics.on_time_diff, true)">
          变化：{{ formatSigned(comparison.delta_metrics.on_time_diff) }} 个百分点
        </div>
      </div>

      <div class="t21-kpi-card">
        <div class="t21-kpi-label">设备利用率（前 → 后）</div>
        <div class="t21-kpi-value">
          {{ comparison.before_metrics.machine_utilization }}% → {{ comparison.after_metrics.machine_utilization }}%
        </div>
        <div :class="diffClass(comparison.delta_metrics.utilization_diff, true)">
          变化：{{ formatSigned(comparison.delta_metrics.utilization_diff) }} 个百分点
        </div>
      </div>

      <div class="t21-kpi-card">
        <div class="t21-kpi-label">换型次数（前 → 后）</div>
        <div class="t21-kpi-value">
          {{ comparison.before_metrics.changeover_count }} → {{ comparison.after_metrics.changeover_count }} 次
        </div>
        <div :class="diffClass(comparison.delta_metrics.changeover_diff, false)">
          变化：{{ formatSigned(comparison.delta_metrics.changeover_diff) }} 次
        </div>
      </div>

      <div class="t21-kpi-card">
        <div class="t21-kpi-label">总完工时长（前 → 后）</div>
        <div class="t21-kpi-value">
          {{ comparison.before_metrics.makespan }} → {{ comparison.after_metrics.makespan }} 分
        </div>
        <div :class="diffClass(comparison.delta_metrics.makespan_diff, false)">
          变化：{{ formatSigned(comparison.delta_metrics.makespan_diff) }} 分钟
        </div>
      </div>
    </div>

    <!-- 重调度前/后双甘特图并排对比：左侧按 before_schedule_id 回溯旧方案，右侧展示重调度新方案 -->
    <div class="t21-card" style="margin: 16px 0">
      <div class="t21-section-title">
        <span>重调度前后甘特图对比</span>
        <span style="font-size: 12px; font-weight: 400; color: #64748b">
          红色虚线：扰动时刻 | 红色边框高亮：受影响/变动任务（未变动任务已半透明淡化）
        </span>
      </div>
      <div class="diff-gantt-grid">
        <div class="diff-gantt-column">
          <div class="diff-gantt-title">
            重调度前 · 方案 {{ comparison.before_schedule_id }}
          </div>
          <el-empty v-if="beforeLoading" description="正在加载旧方案…" :image-size="60" />
          <el-empty v-else-if="beforeError" :description="beforeError" :image-size="60" />
          <el-empty v-else-if="!beforeTasks.length" description="旧方案暂无任务数据" :image-size="60" />
          <GanttChart
            v-else
            :tasks="beforeTasks"
            :disturbance-time="disturbanceTime"
            :height="300"
          />
        </div>
        <div class="diff-gantt-column">
          <div class="diff-gantt-title">
            重调度后（当前生效） · 方案 {{ comparison.after_schedule?.schedule_id || '-' }}
          </div>
          <el-empty v-if="!afterTasks.length" description="新方案暂无任务数据" :image-size="60" />
          <GanttChart
            v-else
            :tasks="afterTasks"
            :machines="machines"
            :affected-task-ids="comparison.affected_task_ids"
            :dim-unaffected="true"
            :current-time="currentTime"
            :disturbance-time="disturbanceTime"
            :height="300"
          />
        </div>
      </div>
    </div>

    <!-- 受扰动重排的任务明细对比表 -->
    <el-table :data="affectedTasks" size="small" border max-height="220">
      <el-table-column prop="task_id" label="变动任务 ID" width="110" />
      <el-table-column prop="order_id" label="订单" width="90" />
      <el-table-column label="产品" width="85">
        <template #default="{ row }">产品 {{ row.product_type }}</template>
      </el-table-column>
      <el-table-column label="工序" width="115">
        <template #default="{ row }">{{ formatProcess(row.process_id) }}</template>
      </el-table-column>
      <el-table-column prop="machine_id" label="新分配设备" width="110" />
      <el-table-column label="新时间窗（分钟）" min-width="160">
        <template #default="{ row }">{{ row.start_time }} ~ {{ row.end_time }}</template>
      </el-table-column>
      <el-table-column label="状态" width="110">
        <template #default="{ row }">{{ formatTaskStatus(row.status) }}</template>
      </el-table-column>
    </el-table>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import GanttChart from '@/components/GanttChart.vue'
import { t21Api } from '@/api/t21Api'
import { formatProcess, formatTaskStatus } from '@/utils/labels'

const props = defineProps({
  comparison: { type: Object, default: null },
  machines: { type: Array, default: () => [] },
  currentTime: { type: Number, default: null }
})

// 通过 before_schedule_id 回溯拉取的旧方案完整结果；供左侧甘特图渲染
const beforeSchedule = ref(null)
const beforeLoading = ref(false)
const beforeError = ref('')

// 扰动爆发时刻，作为两张甘特图共同的红色竖向参照线
const disturbanceTime = computed(() => props.comparison?.event?.event_time ?? null)

// 左侧旧方案任务列表
const beforeTasks = computed(() => beforeSchedule.value?.tasks || [])

// 右侧新方案任务列表
const afterTasks = computed(() => props.comparison?.after_schedule?.tasks || [])

// 监听对比报告中旧方案编号变化，按 before_schedule_id 拉取旧方案；供双甘特图对比展示
watch(
  () => props.comparison?.before_schedule_id,
  async (scheduleId) => {
    beforeSchedule.value = null
    beforeError.value = ''
    beforeLoading.value = false
    if (!scheduleId) return
    beforeLoading.value = true
    try {
      const detail = await t21Api.getScheduleDetail(scheduleId)
      // 防止快速连续注入扰动时旧请求后返回覆盖最新对比结果
      if (props.comparison?.before_schedule_id === scheduleId) {
        beforeSchedule.value = detail
      }
    } catch (err) {
      if (props.comparison?.before_schedule_id === scheduleId) {
        beforeError.value = err.message || '旧方案加载失败'
      }
    } finally {
      if (props.comparison?.before_schedule_id === scheduleId) {
        beforeLoading.value = false
      }
    }
  },
  { immediate: true }
)

// 将后端事件枚举映射为中文标签；供面板标题展示
const eventLabel = computed(() => {
  const t = props.comparison?.event?.event_type
  if (t === 'NEW_ORDER') return '紧急插单'
  if (t === 'MACHINE_FAILURE') return '设备故障'
  if (t === 'MATERIAL_SHORTAGE') return '物料短缺'
  return t || ''
})

// 从重调度新方案中筛选出时间或设备发生变动的任务；供明细表渲染
const affectedTasks = computed(() => {
  if (!props.comparison) return []
  const set = new Set(props.comparison.affected_task_ids || [])
  return (props.comparison.after_schedule?.tasks || []).filter((t) => set.has(t.task_id))
})

/** 格式化指标差值，正数补 + 号方便一眼看清增减方向；供对比卡片调用。 */
function formatSigned(val) {
  const num = Number(val || 0)
  return num > 0 ? `+${num}` : `${num}`
}

/** 按指标优劣方向（higherBetter）返回绿色正向或橙色提醒样式；供对比卡片调用。 */
function diffClass(val, higherBetter) {
  const num = Number(val || 0)
  if (num === 0) return 'diff-neutral'
  const good = higherBetter ? num > 0 : num < 0
  return good ? 'diff-good' : 'diff-warn'
}
</script>

<style scoped>
/* 前后两张甘特图并排布局；窄屏自动降为单列，避免图表被挤压变形 */
.diff-gantt-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.diff-gantt-column {
  min-width: 0;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 10px;
  background: #f8fafc;
}

.diff-gantt-title {
  font-size: 13px;
  font-weight: 600;
  color: #334155;
  margin-bottom: 8px;
}

@media (max-width: 1100px) {
  .diff-gantt-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.diff-good {
  font-size: 12px;
  color: #059669;
  margin-top: 4px;
  font-weight: 600;
}

.diff-warn {
  font-size: 12px;
  color: #d97706;
  margin-top: 4px;
  font-weight: 600;
}

.diff-neutral {
  font-size: 12px;
  color: #64748b;
  margin-top: 4px;
}
</style>
