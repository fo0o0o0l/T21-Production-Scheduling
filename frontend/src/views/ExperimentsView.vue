<!-- 5. 实验对比分析页：触发对照实验、ECharts 指标对比图与原始实验汇总明细表
     调用方：src/router/index.js（/experiments）。 -->
<template>
  <div>
    <!-- 顶部对照实验触发栏 -->
    <div class="t21-card" style="margin-bottom: 16px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px">
      <div style="display: flex; flex-direction: column; gap: 4px">
        <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap">
          <span style="font-weight: 700">对照实验控制台</span>
          <el-tag type="info">离线批量对照实验室（独立于实时仿真运行）</el-tag>
        </div>
        <span style="font-size: 12px; color: #64748b">
          说明：本页使用独立场景副本批量对比 FIFO 与智能协同算法性能，不随监控页实时仿真时钟联动，也不会干扰当前产线推演进度。
        </span>
      </div>
      <div style="display: flex; gap: 8px">
        <el-button type="primary" :loading="store.loading" @click="handleRunExperiments">运行对比实验并入库</el-button>
        <el-button @click="loadResults">刷新实验结果</el-button>
      </div>
    </div>

    <!-- 实验组汇总统计卡（直接对齐任务书 >=15% / >=10% 验收标准） -->
    <div v-if="summaryStats" class="t21-kpi-grid">
      <div class="t21-kpi-card">
        <div class="t21-kpi-label">先到先排平均按期交付率</div>
        <div class="t21-kpi-value">{{ summaryStats.fifoOnTime }}%</div>
      </div>
      <div class="t21-kpi-card">
        <div class="t21-kpi-label">智能协同平均按期交付率</div>
        <div class="t21-kpi-value" style="color: #2563eb">{{ summaryStats.gaOnTime }}%</div>
      </div>
      <div class="t21-kpi-card">
        <div class="t21-kpi-label">交付率平均相对提升（目标 ≥15%）</div>
        <div class="t21-kpi-value" :style="{ color: summaryStats.relOnTime >= 15 ? '#059669' : '#d97706' }">
          {{ summaryStats.relOnTime }}%
        </div>
      </div>
      <div class="t21-kpi-card">
        <div class="t21-kpi-label">利用率平均相对提升（目标 ≥10%）</div>
        <div class="t21-kpi-value" :style="{ color: summaryStats.relUtil >= 10 ? '#059669' : '#d97706' }">
          {{ summaryStats.relUtil }}%
        </div>
      </div>
    </div>

    <!-- ECharts 分组柱状对比图 -->
    <div class="t21-card" style="margin-bottom: 16px">
      <h3 class="t21-section-title">各实验组核心指标对比图（ECharts）</h3>
      <el-empty v-if="!store.experimentRecords.length" description="暂无实验记录，请点击「运行对比实验并入库」" />
      <div v-else ref="chartRef" style="width: 100%; height: 320px"></div>
    </div>

    <!-- 各实验组原始运行结果与自动断言明细表 -->
    <div class="t21-card">
      <div class="t21-section-title">
        <span>实验原始结果明细（共 {{ store.experimentRecords.length }} 条）</span>
      </div>
      <el-table :data="store.experimentRecords" size="small" border stripe max-height="360">
        <el-table-column prop="experiment_id" label="实验组" width="85" />
        <el-table-column label="测试场景" width="130">
          <template #default="{ row }">{{ formatScenario(row.scenario) }}</template>
        </el-table-column>
        <el-table-column label="调度算法" width="185">
          <template #default="{ row }">{{ formatAlgorithm(row.algorithm) }}</template>
        </el-table-column>
        <el-table-column prop="seed" label="种子" width="65" />
        <el-table-column prop="on_time_rate" label="交付率(%)" width="90" />
        <el-table-column prop="on_time_rel_vs_fifo" label="相对提升(%)" width="100" />
        <el-table-column prop="machine_utilization" label="利用率(%)" width="90" />
        <el-table-column prop="changeover_count" label="换型次数" width="85" />
        <el-table-column prop="makespan" label="总完工时长" width="95" />
        <el-table-column prop="reschedule_seconds" label="耗时(秒)" width="85" />
        <el-table-column label="自动断言" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="row.assert_passed ? 'success' : 'danger'">
              {{ row.assert_passed ? '通过(0%)' : '失败' }}
            </el-tag>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { ElMessage } from 'element-plus'
import { useSystemStore } from '@/stores/systemStore'
import { formatAlgorithm, formatScenario } from '@/utils/labels'

const store = useSystemStore()
const chartRef = ref(null)
let chartInstance = null
let resizeObserver = null

// 按全部实验组汇总 FIFO 与 GA+合同网均值，并按第 1.3 节公式计算平均相对提升率
const summaryStats = computed(() => {
  const rows = store.experimentRecords || []
  const fifo = rows.filter((r) => r.algorithm === 'FIFO')
  const ga = rows.filter((r) => r.algorithm === 'GA_CONTRACT_NET')
  if (!fifo.length || !ga.length) return null

  const avg = (arr, fn) => arr.reduce((acc, x) => acc + fn(x), 0) / arr.length
  const fifoOnTime = avg(fifo, (x) => x.on_time_rate)
  const gaOnTime = avg(ga, (x) => x.on_time_rate)
  const fifoUtil = avg(fifo, (x) => x.machine_utilization)
  const gaUtil = avg(ga, (x) => x.machine_utilization)

  return {
    fifoOnTime: fifoOnTime.toFixed(1),
    gaOnTime: gaOnTime.toFixed(1),
    relOnTime: fifoOnTime > 0 ? (((gaOnTime - fifoOnTime) / fifoOnTime) * 100).toFixed(1) : '0.0',
    relUtil: fifoUtil > 0 ? (((gaUtil - fifoUtil) / fifoUtil) * 100).toFixed(1) : '0.0'
  }
})

/** 绘制 先到先排 vs 智能协同 交付率/利用率柱状对比图；切页重挂载时自动校验并重建 DOM 绑定。 */
function renderChart() {
  if (!chartRef.value) return
  if (chartInstance && chartInstance.getDom() !== chartRef.value) {
    resizeObserver?.disconnect()
    chartInstance.dispose()
    chartInstance = null
  }
  if (!chartInstance) {
    chartInstance = echarts.init(chartRef.value)
    resizeObserver = new ResizeObserver(() => chartInstance?.resize())
    resizeObserver.observe(chartRef.value)
  }

  const rows = store.experimentRecords || []
  const expIds = Array.from(new Set(rows.map((r) => r.experiment_id)))
  const fifoMap = Object.fromEntries(rows.filter((r) => r.algorithm === 'FIFO').map((r) => [r.experiment_id, r]))
  const gaMap = Object.fromEntries(rows.filter((r) => r.algorithm === 'GA_CONTRACT_NET').map((r) => [r.experiment_id, r]))

  chartInstance.setOption(
    {
      tooltip: { trigger: 'axis' },
      legend: { data: ['先到先排 交付率', '智能协同 交付率', '先到先排 利用率', '智能协同 利用率'] },
      grid: { left: 48, right: 24, top: 40, bottom: 32 },
      xAxis: { type: 'category', data: expIds },
      yAxis: { type: 'value', max: 100, name: '%' },
      series: [
        { name: '先到先排 交付率', type: 'bar', data: expIds.map((id) => fifoMap[id]?.on_time_rate ?? 0), itemStyle: { color: '#94a3b8' } },
        { name: '智能协同 交付率', type: 'bar', data: expIds.map((id) => gaMap[id]?.on_time_rate ?? 0), itemStyle: { color: '#2563eb' } },
        { name: '先到先排 利用率', type: 'bar', data: expIds.map((id) => fifoMap[id]?.machine_utilization ?? 0), itemStyle: { color: '#cbd5e1' } },
        { name: '智能协同 利用率', type: 'bar', data: expIds.map((id) => gaMap[id]?.machine_utilization ?? 0), itemStyle: { color: '#059669' } }
      ]
    },
    true
  )
}

/** 从后端加载历史实验记录并等待 DOM 就绪后绘制图表；在 onMounted 与「刷新实验结果」点击时调用。 */
async function loadResults() {
  await store.fetchExperiments()
  await nextTick()
  renderChart()
}

/** 触发后端执行对照实验并刷新图表与明细表；由「运行对比实验并入库」按钮调用。 */
async function handleRunExperiments() {
  try {
    await store.runExperiments(42)
    ElMessage.success('对比实验执行完成并已持久化到数据库')
    await nextTick()
    renderChart()
  } catch (err) {
    ElMessage.error(err.message)
  }
}

// 挂载后立即读取历史实验数据
onMounted(loadResults)

// 销毁 ResizeObserver 与 ECharts 实例防止内存泄漏
onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  chartInstance?.dispose()
})

// 监听实验数据变化，确保异步加载后重绘柱状图
watch(
  () => store.experimentRecords,
  async () => {
    await nextTick()
    renderChart()
  },
  { deep: true }
)
</script>
