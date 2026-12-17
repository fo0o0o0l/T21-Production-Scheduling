<!-- 多智能体协同实时工作流画布：5 阶段交互步骤条 + SVG 角色协同拓扑图 + 分步演示回放
     调用方：AgentCenterView.vue。 -->
<template>
  <div class="t21-card workflow-shell">
    <!-- 顶部标题与一键协同/分步回放按钮 -->
    <div class="t21-section-title" style="margin-bottom: 12px">
      <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap">
        <span>多智能体协同实时工作流</span>
        <el-tag type="primary" effect="plain">共 {{ agents.length }} 个在线智能体</el-tag>
        <el-tag :type="isLiveMode ? 'success' : 'info'" :effect="isLiveMode ? 'dark' : 'plain'">
          当前时钟：{{ Number(simulationTime || 0).toFixed(1) }} 分
        </el-tag>
        <el-tag v-if="running" type="success" effect="light">
          自动推演同步中 · 在制 {{ runningTasks.length }} 道
        </el-tag>
        <el-tag v-else-if="currentSchedule" type="success" effect="light">
          生效方案：{{ currentSchedule.schedule_id }}（{{ (currentSchedule.tasks || []).length }} 道工序）
        </el-tag>
      </div>
      <div style="display: flex; gap: 8px; flex-wrap: wrap">
        <el-button type="primary" size="small" :loading="loading" @click="$emit('run-negotiation')">
          发起一轮协同排产
        </el-button>
        <el-button
          size="small"
          :type="playing ? 'warning' : 'success'"
          plain
          :disabled="!messages.length"
          @click="togglePlayback"
        >
          {{ playing ? '停止分步回放' : '分步回放工作流' }}
        </el-button>
        <el-button v-if="activeStep !== 0" size="small" text @click="selectStep(0)">查看全局概览</el-button>
      </div>
    </div>

    <!-- 5 阶段可点击交互步骤条（点击可定格高亮对应交互路径） -->
    <div class="stepper-row">
      <button
        v-for="step in stepItems"
        :key="step.id"
        type="button"
        class="step-pill"
        :class="{ 'is-active': activeStep === step.id, 'has-data': step.count > 0 }"
        @click="selectStep(step.id)"
      >
        <span class="step-badge">{{ step.id }}</span>
        <span class="step-meta">
          <span class="step-name">{{ step.title }}</span>
          <span class="step-count">{{ step.count }} 条交互</span>
        </span>
      </button>
    </div>

    <!-- 四角色协同 SVG 实时拓扑图 -->
    <div class="svg-wrap">
      <svg viewBox="0 0 980 330" class="workflow-svg" role="img" aria-label="多智能体协同拓扑工作流">
        <defs>
          <marker id="wf-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#64748b" />
          </marker>
          <marker id="wf-arrow-active" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#2563eb" />
          </marker>
          <marker id="wf-arrow-warn" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#dc2626" />
          </marker>
          <marker id="wf-arrow-live" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#059669" />
          </marker>
        </defs>

        <!-- 连线 1：订单代理群 -> 调度协调中枢 -->
        <path
          d="M 215 110 C 280 110, 315 80, 385 80"
          :class="edgeClass([1])"
          :marker-end="edgeMarker([1])"
        />
        <g transform="translate(295, 76)">
          <rect x="-46" y="-12" width="92" height="22" rx="11" :fill="pillBg([1])" stroke="#cbd5e1" />
          <text text-anchor="middle" y="3" class="edge-label">提报 {{ counts.orderReq }} 次</text>
        </g>

        <!-- 连线 2：调度中枢 <-> 物料齐套管家 -->
        <path
          d="M 455 125 L 330 220"
          :class="edgeClass([2])"
          :marker-end="edgeMarker([2])"
        />
        <g transform="translate(382, 174)">
          <rect x="-52" y="-12" width="104" height="22" rx="11" :fill="pillBg([2])" stroke="#cbd5e1" />
          <text text-anchor="middle" y="3" class="edge-label">齐套核查 {{ counts.materialCheck }} 次</text>
        </g>

        <!-- 连线 3a：调度中枢 -> 设备代理群（CFP 招标） -->
        <path
          d="M 595 70 C 655 55, 685 55, 735 75"
          :class="edgeClass([3])"
          :marker-end="edgeMarker([3])"
        />
        <g transform="translate(665, 44)">
          <rect x="-46" y="-12" width="92" height="22" rx="11" :fill="pillBg([3])" stroke="#cbd5e1" />
          <text text-anchor="middle" y="3" class="edge-label">招标 {{ counts.cfp }} 次</text>
        </g>

        <!-- 连线 3b：设备代理群 -> 调度中枢（PROPOSE 报价） -->
        <path
          d="M 735 102 C 685 118, 655 118, 595 96"
          :class="edgeClass([3])"
          :marker-end="edgeMarker([3])"
        />
        <g transform="translate(665, 118)">
          <rect x="-46" y="-12" width="92" height="22" rx="11" :fill="pillBg([3])" stroke="#cbd5e1" />
          <text text-anchor="middle" y="3" class="edge-label">报价 {{ counts.propose }} 份</text>
        </g>

        <!-- 连线 4a：调度中枢 <-> GA 优化引擎 -->
        <path
          d="M 515 125 L 625 220"
          :class="edgeClass([4])"
          :marker-end="edgeMarker([4])"
        />
        <g transform="translate(578, 174)">
          <rect x="-54" y="-12" width="108" height="22" rx="11" :fill="pillBg([4])" stroke="#cbd5e1" />
          <text text-anchor="middle" y="3" class="edge-label">择优授标 {{ counts.accept }} 项</text>
        </g>

        <!-- 连线 4b：GA 优化结果 -> 设备代理群（ACCEPT/REJECT/INFORM） -->
        <path
          d="M 710 250 C 770 250, 800 235, 815 210"
          :class="edgeClass([4, 5])"
          :marker-end="edgeMarker([4, 5])"
        />
        <g transform="translate(768, 255)">
          <rect x="-52" y="-12" width="104" height="22" rx="11" :fill="pillBg([4, 5])" stroke="#cbd5e1" />
          <text text-anchor="middle" y="3" class="edge-label">广播 {{ counts.inform }} 次</text>
        </g>

        <!-- 连线 5：异常故障告警闭环（设备/物料 -> 调度中枢） -->
        <path
          d="M 735 162 C 660 155, 625 142, 590 118"
          :class="edgeClass([5], counts.failure > 0)"
          :marker-end="counts.failure > 0 ? 'url(#wf-arrow-warn)' : edgeMarker([5])"
        />
        <g transform="translate(665, 162)">
          <rect
            x="-50"
            y="-12"
            width="100"
            height="22"
            rx="11"
            :fill="counts.failure > 0 ? '#fef2f2' : pillBg([5])"
            :stroke="counts.failure > 0 ? '#fca5a5' : '#cbd5e1'"
          />
          <text text-anchor="middle" y="3" :fill="counts.failure > 0 ? '#dc2626' : '#334155'" class="edge-label">
            告警重排 {{ counts.failure }} 次
          </text>
        </g>

        <!-- 节点 1：订单代理群 -->
        <g transform="translate(20, 62)" class="node-group" :class="{ 'node-active': isNodeActive([1]) }" @click="selectStep(1)">
          <rect width="195" height="96" rx="12" class="node-box node-order" />
          <text x="16" y="30" class="node-title">订单代理群</text>
          <text x="16" y="52" class="node-sub">{{ orderCount }} 个客户订单代理</text>
          <text x="16" y="74" class="node-tag">提报交期、批量与优先级</text>
        </g>

        <!-- 节点 2：调度协调中枢 -->
        <g transform="translate(385, 32)" class="node-group" :class="{ 'node-active': isNodeActive([1, 2, 3, 4, 5]) }" @click="selectStep(3)">
          <rect width="210" height="94" rx="12" class="node-box node-scheduler" />
          <text x="16" y="30" class="node-title">调度协调中枢</text>
          <text x="16" y="52" class="node-sub">
            {{ isLiveMode || simulationTime > 0 ? `时钟 ${Number(simulationTime || 0).toFixed(1)} 分 · 在制 ${runningTasks.length} 道` : 'SchedulerAgent' }}
          </text>
          <text x="16" y="74" class="node-tag">统筹招标、核料、择优与重排</text>
        </g>

        <!-- 节点 3：物料齐套管家 -->
        <g transform="translate(215, 222)" class="node-group" :class="{ 'node-active': isNodeActive([2, 5]) }" @click="selectStep(2)">
          <rect width="205" height="86" rx="12" class="node-box node-material" />
          <text x="16" y="28" class="node-title">物料齐套管家</text>
          <text x="16" y="49" class="node-sub">MaterialAgent</text>
          <text x="16" y="70" class="node-tag">核查库存 + 在途补货 + 缺料告警</text>
        </g>

        <!-- 节点 4：GA+合同网优化引擎 -->
        <g transform="translate(520, 222)" class="node-group" :class="{ 'node-active': isNodeActive([4]) }" @click="selectStep(4)">
          <rect width="205" height="86" rx="12" class="node-box node-engine" />
          <text x="16" y="28" class="node-title">GA + 合同网寻优引擎</text>
          <text x="16" y="49" class="node-sub">
            {{ currentSchedule ? `${currentSchedule.algorithm} · ${currentSchedule.schedule_id}` : '待生成全局最优解' }}
          </text>
          <text x="16" y="70" class="node-tag">结合标书全局寻优 + 10 项约束断言</text>
        </g>

        <!-- 节点 5：产线设备代理群（含实时状态灯与正在加工工序） -->
        <g transform="translate(730, 32)" class="node-group" :class="{ 'node-active': isNodeActive([3, 4, 5]) }" @click="selectStep(3)">
          <rect width="236" height="176" rx="12" class="node-box node-device" />
          <text x="14" y="28" class="node-title">设备代理群（{{ machines.length }} 台）</text>
          <text x="14" y="48" class="node-sub">DeviceAgent 竞标与实时执行</text>
          <g v-for="(m, idx) in machines.slice(0, 8)" :key="m.machine_id" :transform="`translate(${14 + (idx % 2) * 112}, ${68 + Math.floor(idx / 2) * 25})`">
            <circle cx="5" cy="-4" r="5" :fill="machineDotColor(m.status)" />
            <text
              x="14"
              y="0"
              class="machine-mini"
              :fill="runningTaskByMachine[m.machine_id] ? '#047857' : '#1e293b'"
            >
              {{ m.machine_id }} {{ machineLabel(m) }}
            </text>
          </g>
        </g>
      </svg>
    </div>

    <!-- 当前阶段通俗文字说明条 -->
    <div class="stage-banner" :class="{ 'is-warn': activeStep === 5 && counts.failure > 0, 'is-live': activeStep === 0 && isLiveMode }">
      <strong>{{ activeStepInfo.title }}：</strong>
      <span>{{ activeStepInfo.desc }}</span>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'

const props = defineProps({
  agents: { type: Array, default: () => [] },
  messages: { type: Array, default: () => [] },
  machines: { type: Array, default: () => [] },
  currentSchedule: { type: Object, default: null },
  running: { type: Boolean, default: false },
  simulationTime: { type: Number, default: 0 },
  tasks: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false }
})

defineEmits(['run-negotiation'])

const activeStep = ref(0)
const playing = ref(false)
let playTimer = null

const orderCount = computed(() => props.agents.filter((a) => a.role === 'ORDER').length)

// 计算当前正在加工的工序与各设备对应的任务编号
const runningTasks = computed(() => {
  const list = props.tasks || []
  const explicit = list.filter((t) => t.status === 'RUNNING')
  if (explicit.length) return explicit
  const now = Number(props.simulationTime || 0)
  if (now <= 0) return []
  return list.filter(
    (t) => t.status !== 'COMPLETED' && t.start_time !== null && t.end_time !== null && t.start_time <= now && now < t.end_time
  )
})

const completedCount = computed(() => (props.tasks || []).filter((t) => t.status === 'COMPLETED').length)

const runningTaskByMachine = computed(() => {
  const map = {}
  for (const m of props.machines || []) {
    if (m.current_task_id) map[m.machine_id] = m.current_task_id
  }
  for (const t of runningTasks.value) {
    if (t.machine_id) map[t.machine_id] = t.task_id
  }
  return map
})

const isLiveMode = computed(() => props.running || runningTasks.value.length > 0)

// 按协同阶段实时统计各类型报文条数
const counts = computed(() => {
  const list = props.messages || []
  let orderReq = 0
  let materialCheck = 0
  let cfp = 0
  let propose = 0
  let accept = 0
  let reject = 0
  let inform = 0
  let failure = 0

  for (const m of list) {
    const stage = m.payload?.stage
    if (stage === 'ORDER_REQUEST' || stage === 'URGENT_ORDER_INSERT') {
      orderReq += 1
      continue
    }
    if (stage === 'MATERIAL_CHECK') {
      materialCheck += 1
      continue
    }
    if (stage === 'RESCHEDULE_COMPLETE') {
      inform += 1
      continue
    }
    if (m.message_type === 'CFP') cfp += 1
    else if (m.message_type === 'PROPOSE') propose += 1
    else if (m.message_type === 'ACCEPT') accept += 1
    else if (m.message_type === 'REJECT') reject += 1
    else if (m.message_type === 'INFORM') inform += 1
    else if (m.message_type === 'FAILURE') failure += 1
  }

  return { orderReq, materialCheck, cfp, propose, accept, reject, inform, failure }
})

const stepItems = computed(() => [
  { id: 1, title: '订单提报需求', count: counts.value.orderReq },
  { id: 2, title: '物料齐套核查', count: counts.value.materialCheck },
  { id: 3, title: '招标与设备报价', count: counts.value.cfp + counts.value.propose },
  { id: 4, title: '择优授标派单', count: counts.value.accept + counts.value.reject },
  { id: 5, title: '全线广播 / 告警', count: counts.value.inform + counts.value.failure }
])

const activeStepInfo = computed(() => {
  const c = counts.value
  const total = (props.messages || []).length
  if (activeStep.value === 0 && isLiveMode.value) {
    const activePairs = Object.entries(runningTaskByMachine.value)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([mid, tid]) => `${mid}→${tid}`)
    const taskTotal = (props.tasks || []).length
    const activeText = activePairs.length
      ? `正在加工：${activePairs.join('、')}`
      : taskTotal > 0 && completedCount.value === taskTotal
        ? '全线计划工序已全部完工'
        : '各设备按计划等待下一道工序释放'
    return {
      title: `实时推演同步中（t = ${Number(props.simulationTime || 0).toFixed(1)} 分 · 已完工 ${completedCount.value}/${taskTotal} 道）`,
      desc: activeText
    }
  }
  if (!total) {
    return {
      title: '等待发起协同排产',
      desc: '点击右上角「发起一轮协同排产」，即可实时观察四类智能体如何从订单提报、齐套核查到竞标派单协同工作。'
    }
  }
  const map = {
    0: {
      title: `全流程总览（累计 ${total} 条协同交互）`,
      desc: `已协同处理 ${c.orderReq} 次订单提报、${c.materialCheck} 次物料核查、${c.cfp} 轮公开招标与 ${c.propose} 份设备报价，完成 ${c.accept} 项中标派单。点击上方任意阶段或「分步回放工作流」可逐段演示。`
    },
    1: {
      title: '第 1 步 · 订单代理上报需求',
      desc: `共有 ${orderCount.value} 个客户订单代理向调度中枢提报产品型号、批量、优先级与交期要求（记录 ${c.orderReq} 条提报/插单报文）。`
    },
    2: {
      title: '第 2 步 · 物料管家核查齐套',
      desc: `物料管家依据各订单 BOM 与在途分批补货计划完成 ${c.materialCheck} 次齐套验证，给出最早可开工齐套时刻，避免产线缺料空等。`
    },
    3: {
      title: '第 3 步 · 调度中枢招标 & 设备代理竞标',
      desc: `调度中枢发出 ${c.cfp} 次公开招标（CFP），具备加工能力的设备代理各自核算换型、故障窗与工人排班，返回 ${c.propose} 份报价标书（PROPOSE）。`
    },
    4: {
      title: '第 4 步 · 多目标择优与授标派单',
      desc: `GA + 合同网寻优引擎结合设备报价与全局交付率/换型代价选出可行方案，发出 ${c.accept} 次中标确认（ACCEPT）和 ${c.reject} 次落选通知（REJECT）。`
    },
    5: {
      title: '第 5 步 · 全线同步与异常闭环',
      desc: c.failure > 0
        ? `已下发 ${c.inform} 次全线广播/完成通知，并捕获 ${c.failure} 次突发异常告警（FAILURE）触发局部重调度闭环。`
        : `已发出 ${c.inform} 次全线同步广播（INFORM），产线设备代理按最终排程方案就绪执行。`
    }
  }
  return map[activeStep.value] || map[0]
})

function selectStep(stepId) {
  stopPlayback()
  activeStep.value = activeStep.value === stepId ? 0 : stepId
}

function stopPlayback() {
  playing.value = false
  if (playTimer) {
    clearInterval(playTimer)
    playTimer = null
  }
}

function togglePlayback() {
  if (playing.value) {
    stopPlayback()
    return
  }
  playing.value = true
  activeStep.value = 1
  playTimer = setInterval(() => {
    if (activeStep.value >= 5) {
      activeStep.value = 0
      stopPlayback()
    } else {
      activeStep.value += 1
    }
  }, 1500)
}

function isNodeActive(steps) {
  return activeStep.value === 0 || steps.includes(activeStep.value)
}

function edgeClass(steps, isWarn = false) {
  const hit = activeStep.value !== 0 && steps.includes(activeStep.value)
  if (isWarn) return hit ? 'edge-line is-warn is-flow' : 'edge-line is-warn'
  if (hit) return 'edge-line is-active is-flow'
  if (activeStep.value === 0 && props.running && steps.some((s) => [3, 4, 5].includes(s))) {
    return 'edge-line is-live is-flow'
  }
  return activeStep.value === 0 && (props.messages || []).length ? 'edge-line is-ready' : 'edge-line'
}

function edgeMarker(steps) {
  if (activeStep.value !== 0 && steps.includes(activeStep.value)) return 'url(#wf-arrow-active)'
  if (activeStep.value === 0 && props.running && steps.some((s) => [3, 4, 5].includes(s))) {
    return 'url(#wf-arrow-live)'
  }
  return 'url(#wf-arrow)'
}

function pillBg(steps) {
  if (activeStep.value !== 0 && steps.includes(activeStep.value)) return '#eff6ff'
  if (activeStep.value === 0 && props.running && steps.some((s) => [3, 4, 5].includes(s))) return '#ecfdf5'
  return '#ffffff'
}

function machineDotColor(status) {
  if (status === 'BUSY') return '#059669'
  if (status === 'DOWN' || status === 'MAINTENANCE') return '#dc2626'
  return '#2563eb'
}

function machineLabel(machine) {
  const tid = runningTaskByMachine.value[machine.machine_id]
  if (tid) return tid
  if (machine.status === 'BUSY') return '加工中'
  if (machine.status === 'DOWN') return '故障'
  if (machine.status === 'MAINTENANCE') return '维护'
  return '空闲'
}

onBeforeUnmount(() => stopPlayback())
</script>

<style scoped>
.workflow-shell {
  margin-bottom: 16px;
}

.stepper-row {
  display: grid;
  grid-template-columns: repeat(5, minmax(135px, 1fr));
  gap: 8px;
  margin-bottom: 12px;
}

.step-pill {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid #cbd5e1;
  background: #f8fafc;
  cursor: pointer;
  text-align: left;
  transition: all 0.2s ease;
}

.step-pill:hover {
  border-color: #60a5fa;
  background: #f0f9ff;
}

.step-pill.is-active {
  border-color: #2563eb;
  background: #eff6ff;
  box-shadow: 0 0 0 2px rgba(37, 99, 235, 0.16);
}

.step-badge {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: #64748b;
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.step-pill.has-data .step-badge {
  background: #0284c7;
}

.step-pill.is-active .step-badge {
  background: #2563eb;
}

.step-meta {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.step-name {
  font-size: 12px;
  font-weight: 700;
  color: #0f172a;
}

.step-count {
  font-size: 11px;
  color: #64748b;
}

.svg-wrap {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 6px;
  overflow-x: auto;
}

.workflow-svg {
  width: 100%;
  min-width: 720px;
  height: auto;
  display: block;
}

.edge-line {
  fill: none;
  stroke: #94a3b8;
  stroke-width: 2;
  opacity: 0.45;
  transition: all 0.25s ease;
}

.edge-line.is-ready {
  opacity: 0.85;
}

.edge-line.is-active {
  stroke: #2563eb;
  stroke-width: 3;
  opacity: 1;
}

.edge-line.is-live {
  stroke: #059669;
  stroke-width: 2.8;
  opacity: 1;
}

.edge-line.is-warn {
  stroke: #dc2626;
  stroke-width: 2.5;
  opacity: 0.95;
}

.edge-line.is-flow {
  stroke-dasharray: 7 5;
  animation: dashFlow 0.9s linear infinite;
}

@keyframes dashFlow {
  to {
    stroke-dashoffset: -24;
  }
}

.edge-label {
  font-size: 11px;
  font-weight: 600;
  fill: #334155;
}

.node-group {
  cursor: pointer;
  opacity: 0.45;
  transition: opacity 0.2s ease;
}

.node-group.node-active {
  opacity: 1;
}

.node-box {
  fill: #ffffff;
  stroke-width: 2;
}

.node-order {
  stroke: #0284c7;
}

.node-scheduler {
  stroke: #2563eb;
  fill: #eff6ff;
}

.node-material {
  stroke: #d97706;
}

.node-engine {
  stroke: #7c3aed;
}

.node-device {
  stroke: #059669;
}

.node-title {
  font-size: 15px;
  font-weight: 700;
  fill: #0f172a;
}

.node-sub {
  font-size: 12px;
  fill: #475569;
}

.node-tag {
  font-size: 11px;
  fill: #64748b;
}

.machine-mini {
  font-size: 11px;
  fill: #1e293b;
  font-weight: 600;
}

.stage-banner {
  margin-top: 10px;
  padding: 10px 14px;
  border-radius: 8px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  font-size: 13px;
  color: #1e3a8a;
  line-height: 1.5;
}

.stage-banner.is-warn {
  background: #fef2f2;
  border-color: #fecaca;
  color: #991b1b;
}

.stage-banner.is-live {
  background: #ecfdf5;
  border-color: #a7f3d0;
  color: #065f46;
}
</style>
