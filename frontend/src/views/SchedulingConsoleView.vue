<!-- 4. 智能调度与实时重调度控制台（核心演示页：算法触发、10项约束断言、ECharts甘特图、Pareto交互与三类扰动实时重调度对比）
     调用方：src/router/index.js（/scheduling）。 -->
<template>
  <div>
    <!-- 顶部调度与扰动操作栏 -->
    <div class="t21-card" style="margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px">
      <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap">
        <span style="font-weight: 700">调度算法：</span>
        <el-select v-model="selectedAlgorithm" style="width: 240px">
          <el-option label="智能协同调度（遗传+合同网）" value="GA_CONTRACT_NET" />
          <el-option label="多目标帕累托寻优（NSGA2）" value="NSGA2" />
          <el-option label="交期换型启发式（EDD）" value="HEURISTIC" />
          <el-option label="先到先排基准（FIFO）" value="FIFO" />
        </el-select>
        <el-button type="primary" :loading="store.loading" @click="handleRunSchedule">生成并下发调度方案</el-button>
      </div>

      <div style="display: flex; gap: 8px; flex-wrap: wrap">
        <el-button type="warning" plain @click="openDisturbance('NEW_ORDER')">+ 注入插单</el-button>
        <el-button type="danger" plain @click="openDisturbance('MACHINE_FAILURE')">+ 注入设备故障</el-button>
        <el-button type="info" plain @click="openDisturbance('MATERIAL_SHORTAGE')">+ 注入物料短缺</el-button>
      </div>
    </div>

    <!-- KPI 指标卡 -->
    <div v-if="displayedObjectives" class="t21-kpi-grid">
      <div class="t21-kpi-card">
        <div class="t21-kpi-label">按期交付率</div>
        <div class="t21-kpi-value" style="color: #2563eb">{{ displayedObjectives.on_time_delivery_rate }}%</div>
      </div>
      <div class="t21-kpi-card">
        <div class="t21-kpi-label">设备利用率</div>
        <div class="t21-kpi-value" style="color: #059669">{{ displayedObjectives.machine_utilization }}%</div>
      </div>
      <div class="t21-kpi-card">
        <div class="t21-kpi-label">换型次数 / 换型总耗时</div>
        <div class="t21-kpi-value">{{ displayedObjectives.changeover_count }} 次 / {{ displayedObjectives.total_setup_time }} 分</div>
      </div>
      <div class="t21-kpi-card">
        <div class="t21-kpi-label">最大完工时间 / 算法耗时</div>
        <div class="t21-kpi-value">{{ displayedObjectives.makespan }} 分 / {{ store.currentSchedule.runtime_seconds }} s</div>
      </div>
    </div>

    <!-- 10 项约束自动断言徽章面板 -->
    <div v-if="store.currentSchedule" class="t21-card" style="margin-bottom: 16px">
      <div class="t21-section-title">
        <span>硬约束自动断言检验报告（10 项校验）</span>
        <el-tag :type="store.currentSchedule.assert_passed ? 'success' : 'danger'" effect="dark">
          {{ store.currentSchedule.assert_passed ? '10/10 自动断言通过 · 约束违反率 0%' : '存在约束违反' }}
        </el-tag>
      </div>
      <div style="display: flex; flex-wrap: wrap; gap: 8px">
        <el-tag
          v-for="rule in constraintRules"
          :key="rule.id"
          :type="violatedRuleSet.has(rule.id) ? 'danger' : 'success'"
          effect="light"
        >
          {{ violatedRuleSet.has(rule.id) ? '✗' : '✓' }} {{ rule.id }} {{ rule.name }}
        </el-tag>
      </div>
    </div>

    <!-- 产线甘特图（未注入扰动或正在预览 Pareto 点时显示单图；注入扰动后直接展示前后对比双图，避免上下重复） -->
    <div v-if="!store.lastComparison || store.activeParetoPointId" class="t21-card" style="margin-bottom: 16px">
      <div class="t21-section-title">
        <span>
          产线调度甘特图（方案 {{ store.currentSchedule?.schedule_id || '未生成' }}
          <template v-if="store.activeParetoPointId"> · 预览帕累托解 {{ store.activeParetoPointId }}</template>）
        </span>
        <div style="display: flex; gap: 8px; align-items: center; font-size: 12px; color: #64748b">
          <span>色块：A蓝 / B绿 / C橙 / D紫 | 琥珀前置段：换型 | 红框阴影：故障窗</span>
          <el-button v-if="store.activeParetoPointId" size="small" @click="store.activeParetoPointId = null">
            恢复推荐最优解
          </el-button>
        </div>
      </div>
      <el-empty v-if="!displayedTasks.length" description="请点击上方「生成并下发调度方案」查看产线甘特图" />
      <GanttChart
        v-else
        :tasks="displayedTasks"
        :machines="store.simulationState.machines"
        :affected-task-ids="store.lastComparison?.affected_task_ids || []"
        :current-time="store.simulationState.simulation_time"
        :disturbance-time="store.lastComparison?.event?.event_time ?? null"
        :height="360"
      />
    </div>

    <!-- 重调度前后对比面板（含前/后双甘特图与变动高亮） -->
    <RescheduleDiffPanel
      :comparison="store.lastComparison"
      :machines="store.simulationState.machines"
      :current-time="store.simulationState.simulation_time"
      style="margin-top: 0; margin-bottom: 16px"
    />

    <!-- 帕累托多目标前沿交互图 -->
    <div v-if="store.currentSchedule?.pareto_front?.length" class="t21-card">
      <div class="t21-section-title">
        <span>多目标优化帕累托前沿（点击散点可即时预览不同权衡解）</span>
        <el-tag type="info">共 {{ store.currentSchedule.pareto_front.length }} 个非支配候选解</el-tag>
      </div>
      <ParetoChart
        :points="store.currentSchedule.pareto_front"
        :active-point-id="store.activeParetoPointId"
        @select-point="handleSelectPareto"
      />
    </div>

    <!-- 现场实时扰动参数注入弹窗 -->
    <el-dialog v-model="disturbDialogVisible" :title="`实时注入扰动：${disturbTitle}`" width="460px">
      <el-form label-width="115px">
        <el-form-item label="触发仿真分钟">
          <el-input-number v-model="disturbForm.event_time" :min="0" :step="10" />
        </el-form-item>

        <template v-if="disturbForm.event_type === 'NEW_ORDER'">
          <el-form-item label="插单编号">
            <el-input v-model="disturbForm.order_id" />
          </el-form-item>
          <el-form-item label="产品类型">
            <el-select v-model="disturbForm.product_type" style="width: 100%">
              <el-option v-for="p in ['A', 'B', 'C', 'D']" :key="p" :label="`产品 ${p}`" :value="p" />
            </el-select>
          </el-form-item>
          <el-form-item label="批量 / 优先级">
            <div style="display: flex; gap: 8px">
              <el-input-number v-model="disturbForm.quantity" :min="1" :max="50" />
              <el-input-number v-model="disturbForm.priority" :min="1" :max="3" />
            </div>
          </el-form-item>
          <el-form-item label="要求交期(分)">
            <el-input-number v-model="disturbForm.due_time" :min="20" :step="20" />
          </el-form-item>
        </template>

        <template v-if="disturbForm.event_type === 'MACHINE_FAILURE'">
          <el-form-item label="故障设备">
            <el-select v-model="disturbForm.machine_id" style="width: 100%">
              <el-option
                v-for="m in store.simulationState.machines"
                :key="m.machine_id"
                :label="`${m.machine_id}（${formatMachineType(m.machine_type)}）`"
                :value="m.machine_id"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="故障结束(分)">
            <el-input-number v-model="disturbForm.down_end" :min="disturbForm.event_time + 10" :step="15" />
          </el-form-item>
          <el-form-item label="故障原因">
            <el-input v-model="disturbForm.reason" />
          </el-form-item>
        </template>

        <template v-if="disturbForm.event_type === 'MATERIAL_SHORTAGE'">
          <el-form-item label="短缺物料">
            <el-select v-model="disturbForm.material_id" style="width: 100%">
              <el-option
                v-for="mat in store.simulationState.materials"
                :key="mat.material_id"
                :label="`${mat.material_id} (${mat.material_name})`"
                :value="mat.material_id"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="库存缺口数量">
            <el-input-number v-model="disturbForm.shortage_qty" :min="5" :step="5" />
          </el-form-item>
          <el-form-item label="补货到达(分)">
            <el-input-number v-model="disturbForm.restock_time" :min="disturbForm.event_time + 5" :step="10" />
          </el-form-item>
          <el-form-item label="补货数量">
            <el-input-number v-model="disturbForm.restock_qty" :min="5" :step="5" />
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="disturbDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="store.loading" @click="submitDisturbance">立即注入并实时重调度</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import GanttChart from '@/components/GanttChart.vue'
import ParetoChart from '@/components/ParetoChart.vue'
import RescheduleDiffPanel from '@/components/RescheduleDiffPanel.vue'
import { useSystemStore } from '@/stores/systemStore'
import { formatMachineType } from '@/utils/labels'

const store = useSystemStore()
const selectedAlgorithm = ref('GA_CONTRACT_NET')
const disturbDialogVisible = ref(false)

const disturbForm = reactive({
  event_type: 'NEW_ORDER',
  event_time: 75,
  order_id: 'O016',
  product_type: 'B',
  quantity: 10,
  priority: 3,
  due_time: 210,
  machine_id: 'M002',
  down_end: 135,
  reason: '主轴过热停机',
  material_id: 'MAT001',
  shortage_qty: 20,
  restock_time: 145,
  restock_qty: 35
})

// 联动保障故障结束、插单交期与补货时刻均合法，防止参数倒挂触发 422 报错
watch(
  () => disturbForm.event_time,
  (t) => {
    if (disturbForm.down_end <= t) disturbForm.down_end = t + 60
    if (disturbForm.due_time < t + 20) disturbForm.due_time = t + 135
    if (disturbForm.restock_time <= t) disturbForm.restock_time = t + 40
  }
)

/** 扫描已有订单编号最大值，生成不重复的新插单编号（如 O016、O017）。 */
function nextAvailableOrderId() {
  let maxNum = 15
  for (const o of store.simulationState.orders || []) {
    const m = /^O(\d+)$/.exec(o.order_id || '')
    if (m) maxNum = Math.max(maxNum, Number(m[1]))
  }
  return `O${String(maxNum + 1).padStart(3, '0')}`
}

// 10 项硬约束校验元数据表（与后端 _runtime_bridge.validate_schedule_rules 的 C01~C10 编号严格一一对应）
const constraintRules = [
  { id: 'C01', name: '设备无重叠' },
  { id: 'C02', name: '工艺路线顺序' },
  { id: 'C03', name: '释放与前序' },
  { id: 'C04', name: '设备工艺能力' },
  { id: 'C05', name: '物料齐套时间' },
  { id: 'C06', name: '人员技能不冲突' },
  { id: 'C07', name: '已完成任务锁定' },
  { id: 'C08', name: '在制中断规则' },
  { id: 'C09', name: '故障窗禁排' },
  { id: 'C10', name: '时长合法性' }
]

// 提取当前方案中存在违反的约束编号集合（正常应为空集）
const violatedRuleSet = computed(() => {
  return new Set((store.currentSchedule?.violations || []).map((v) => v.rule_id))
})

// 若用户点击了 Pareto 散点，则返回对应非支配解；否则返回 null 表示展示默认最优解
const activeParetoPoint = computed(() => {
  if (!store.activeParetoPointId || !store.currentSchedule?.pareto_front) return null
  return store.currentSchedule.pareto_front.find((p) => p.point_id === store.activeParetoPointId) || null
})

// 驱动主甘特图渲染的任务列表（随 Pareto 预览切换而动态联动）
const displayedTasks = computed(() => {
  if (activeParetoPoint.value) return activeParetoPoint.value.tasks
  return store.currentSchedule?.tasks || []
})

// 驱动顶部 KPI 卡片的指标值（随 Pareto 预览切换而动态联动）
const displayedObjectives = computed(() => {
  if (activeParetoPoint.value) return activeParetoPoint.value.objectives
  return store.currentSchedule?.objective_values || null
})

// 扰动弹窗标题中文映射；供弹窗标题绑定
const disturbTitle = computed(() => {
  if (disturbForm.event_type === 'NEW_ORDER') return '紧急插单'
  if (disturbForm.event_type === 'MACHINE_FAILURE') return '设备故障'
  return '物料短缺'
})

/** 触发后端执行选定调度算法，并自动刷新甘特图与 Agent 日志；由「生成并下发调度方案」按钮调用。 */
async function handleRunSchedule() {
  try {
    const res = await store.runScheduling(selectedAlgorithm.value, 42)
    ElMessage.success(`调度完成（${res.schedule_id}），耗时 ${res.runtime_seconds} 秒`)
  } catch (err) {
    ElMessage.error(err.message)
  }
}

/** 响应 ParetoChart 点击事件，把主甘特图与指标卡切换为该权衡解；由 ParetoChart @select-point 触发。 */
function handleSelectPareto(point) {
  store.activeParetoPointId = point.point_id
  ElMessage.info(`已切换预览帕累托方案 ${point.point_id}`)
}

/** 打开任意参数扰动注入弹窗（动态生成不冲突订单号与合法触发时刻）；由顶部 3 个扰动按钮触发。 */
function openDisturbance(type) {
  disturbForm.event_type = type
  disturbForm.event_time = Math.max(40, Math.round(store.simulationState.simulation_time) + 15)
  if (type === 'NEW_ORDER') {
    disturbForm.order_id = nextAvailableOrderId()
    disturbForm.due_time = disturbForm.event_time + 135
  } else if (type === 'MACHINE_FAILURE') {
    disturbForm.down_end = disturbForm.event_time + 60
  } else {
    disturbForm.restock_time = disturbForm.event_time + 40
  }
  disturbDialogVisible.value = true
}

/** 组装对应扰动类型的标准 payload 提交实时重调度；由弹窗「立即注入并实时重调度」按钮调用。 */
async function submitDisturbance() {
  let payload = {}
  if (disturbForm.event_type === 'NEW_ORDER') {
    payload = {
      order: {
        order_id: disturbForm.order_id,
        product_type: disturbForm.product_type,
        quantity: disturbForm.quantity,
        priority: disturbForm.priority,
        release_time: disturbForm.event_time,
        due_time: disturbForm.due_time
      }
    }
  } else if (disturbForm.event_type === 'MACHINE_FAILURE') {
    payload = {
      machine_id: disturbForm.machine_id,
      down_start: disturbForm.event_time,
      down_end: disturbForm.down_end,
      reason: disturbForm.reason
    }
  } else {
    payload = {
      material_id: disturbForm.material_id,
      shortage_qty: disturbForm.shortage_qty,
      restock_time: disturbForm.restock_time,
      restock_qty: disturbForm.restock_qty
    }
  }

  try {
    const cmp = await store.injectDisturbance({
      event_type: disturbForm.event_type,
      event_time: disturbForm.event_time,
      payload
    })
    disturbDialogVisible.value = false
    ElMessage.success(`重调度完成，真实耗时 ${cmp.reschedule_seconds} 秒`)
  } catch (err) {
    ElMessage.error(err.message)
  }
}
</script>
