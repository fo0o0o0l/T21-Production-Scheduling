<!-- ECharts 自定义系列产线甘特图（支持设备分行、产品配色、换型段、故障阴影窗、扰动时刻竖线与变动任务高亮）
     调用方：SchedulingConsoleView.vue 与 RescheduleDiffPanel.vue。 -->
<template>
  <div class="gantt-wrapper">
    <div ref="chartRef" :style="{ width: '100%', height: `${height}px` }"></div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { formatProcess, formatReason } from '@/utils/labels'

const props = defineProps({
  tasks: { type: Array, default: () => [] },
  machines: { type: Array, default: () => [] },
  affectedTaskIds: { type: Array, default: () => [] },
  dimUnaffected: { type: Boolean, default: false },
  disturbanceTime: { type: Number, default: null },
  currentTime: { type: Number, default: null },
  height: { type: Number, default: 360 }
})

const chartRef = ref(null)
let chartInstance = null
let resizeObserver = null

// 产品 A/B/C/D 固定配色表，方便在多设备甘特条上快速分辨合批减换型效果
const productColors = {
  A: '#2563eb',
  B: '#059669',
  C: '#d97706',
  D: '#7c3aed'
}

/**
 * 重绘 ECharts 自定义甘特图；在组件挂载及 tasks/machines/扰动状态变化时由 watch 触发。
 * 为什么用 type: 'custom'：可直接复用已有 ECharts，在一张图内叠加“故障红色阴影窗 + 琥珀换型段 + 加工主段 + 扰动红竖线”。
 */
function renderChart() {
  if (!chartInstance) return
  const machineIds = props.machines.length
    ? props.machines.map((m) => m.machine_id)
    : Array.from(new Set(props.tasks.map((t) => t.machine_id).filter(Boolean))).sort()

  const machineIndexMap = Object.fromEntries(machineIds.map((id, idx) => [id, idx]))
  const affectedSet = new Set(props.affectedTaskIds || [])

  // 1. 构造故障/维护不可用阴影窗数据
  const faultData = []
  for (const m of props.machines) {
    const rowIdx = machineIndexMap[m.machine_id]
    if (rowIdx === undefined) continue
    for (const w of m.unavailable_windows || []) {
      faultData.push([rowIdx, w.start_time, w.end_time, m.machine_id, w.reason || '设备故障'])
    }
  }

  // 2. 构造调度任务甘特条数据
  const taskData = props.tasks
    .filter((t) => t.machine_id && t.start_time != null && t.end_time != null && machineIndexMap[t.machine_id] !== undefined)
    .map((t) => [
      machineIndexMap[t.machine_id],
      t.start_time,
      t.end_time,
      t.setup_time || 0,
      t.task_id,
      t.order_id,
      t.product_type,
      t.process_id,
      (t.worker_ids || []).join(','),
      affectedSet.has(t.task_id) ? 1 : 0
    ])

  const maxTime = Math.max(
    60,
    ...taskData.map((d) => d[2]),
    ...faultData.map((d) => d[2]),
    props.disturbanceTime || 0,
    props.currentTime || 0
  )

  // 动态拼装竖向参照线（蓝线=当前仿真时钟，红虚线=历史扰动时刻）
  const markLines = []
  if (props.currentTime !== null && props.currentTime > 0) {
    markLines.push({
      xAxis: props.currentTime,
      lineStyle: { color: '#2563eb', width: 2, type: 'solid' },
      label: { formatter: `当前 ${Number(props.currentTime).toFixed(1)}分`, color: '#2563eb', fontWeight: 'bold' }
    })
  }
  if (props.disturbanceTime !== null) {
    markLines.push({
      xAxis: props.disturbanceTime,
      lineStyle: { color: '#dc2626', width: 2, type: 'dashed' },
      label: { formatter: `扰动 t=${props.disturbanceTime}`, color: '#dc2626', fontWeight: 'bold' }
    })
  }

  const option = {
    tooltip: {
      trigger: 'item',
      backgroundColor: 'rgba(15, 23, 42, 0.92)',
      textStyle: { color: '#f8fafc', fontSize: 12 },
      formatter: (params) => {
        if (params.seriesName === '故障停机窗') {
          const [, s, e, mId, reason] = params.value
          return `<b>${mId} 不可用窗口</b><br/>时段：${s.toFixed(1)} ~ ${e.toFixed(1)} 分钟<br/>原因：${formatReason(reason)}`
        }
        const [, s, e, setup, tid, oid, ptype, proc, workers, isAffected] = params.value
        return [
          `<b>${tid}（订单 ${oid} / 产品 ${ptype}）</b>${isAffected ? ' <span style="color:#fbbf24">[受扰动重排]</span>' : ''}`,
          `工序：${formatProcess(proc)} (${proc}) | 人员：${workers || '-'}`,
          `起止：${s.toFixed(1)} ~ ${e.toFixed(1)} 分钟（总耗时 ${(e - s).toFixed(1)} 分钟）`,
          `换型耗时：${setup.toFixed(1)} 分钟`
        ].join('<br/>')
      }
    },
    grid: { left: 72, right: 24, top: 28, bottom: 36 },
    xAxis: {
      type: 'value',
      name: '仿真分钟',
      min: 0,
      max: Math.ceil(maxTime * 1.05),
      splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } }
    },
    yAxis: {
      type: 'category',
      data: machineIds,
      inverse: true,
      axisLine: { lineStyle: { color: '#cbd5e1' } }
    },
    series: [
      {
        name: '故障停机窗',
        type: 'custom',
        silent: false,
        z: 1,
        // 将仿真起止时间 [start, end] 通过 api.coord 换算为画布像素坐标，绘制红色半透明停机背景条
        renderItem: (params, api) => {
          const rowIdx = api.value(0)
          const start = api.coord([api.value(1), rowIdx])
          const end = api.coord([api.value(2), rowIdx])
          const bandHeight = api.size([0, 1])[1] * 0.78
          return {
            type: 'rect',
            shape: {
              x: start[0],
              y: start[1] - bandHeight / 2,
              width: Math.max(2, end[0] - start[0]),
              height: bandHeight
            },
            style: {
              fill: 'rgba(239, 68, 68, 0.16)',
              stroke: '#ef4444',
              lineDash: [4, 3],
              lineWidth: 1
            }
          }
        },
        data: faultData
      },
      {
        name: '生产任务',
        type: 'custom',
        z: 3,
        // 双段矩形拼接：先画前置换型段（琥珀色），再紧贴绘制加工段（按产品着色，受扰动任务标红边框）
        renderItem: (params, api) => {
          const rowIdx = api.value(0)
          const startVal = api.value(1)
          const endVal = api.value(2)
          const setupVal = api.value(3)
          const oid = api.value(5)
          const ptype = api.value(6)
          const proc = api.value(7)
          const isAffected = api.value(9) === 1

          const startPt = api.coord([startVal, rowIdx])
          const procStartPt = api.coord([startVal + setupVal, rowIdx])
          const endPt = api.coord([endVal, rowIdx])
          const barHeight = Math.min(26, api.size([0, 1])[1] * 0.62)
          const y = startPt[1] - barHeight / 2
          const baseColor = productColors[ptype] || '#475569'
          const totalWidth = Math.max(3, endPt[0] - startPt[0])
          const setupWidth = Math.max(0, procStartPt[0] - startPt[0])
          const muted = props.dimUnaffected && affectedSet.size > 0 && !isAffected

          const children = []
          if (setupWidth > 1) {
            children.push({
              type: 'rect',
              shape: { x: startPt[0], y, width: setupWidth, height: barHeight, r: [3, 0, 0, 3] },
              style: { fill: '#f59e0b', opacity: muted ? 0.25 : 0.55 }
            })
          }
          children.push({
            type: 'rect',
            shape: {
              x: procStartPt[0],
              y,
              width: Math.max(2, endPt[0] - procStartPt[0]),
              height: barHeight,
              r: setupWidth > 1 ? [0, 3, 3, 0] : 3
            },
            style: {
              fill: baseColor,
              opacity: muted ? 0.35 : 1,
              stroke: isAffected ? '#dc2626' : '#ffffff',
              lineWidth: isAffected ? 2.4 : 1
            }
          })
          if (totalWidth > 42) {
            children.push({
              type: 'text',
              style: {
                text: `${oid}-${proc}`,
                x: startPt[0] + totalWidth / 2,
                y: startPt[1],
                textAlign: 'center',
                textVerticalAlign: 'middle',
                fill: '#ffffff',
                opacity: muted ? 0.55 : 1,
                fontSize: 10,
                fontWeight: 600
              }
            })
          }
          return { type: 'group', children }
        },
        data: taskData,
        markLine: markLines.length ? { symbol: 'none', data: markLines } : undefined
      }
    ]
  }

  chartInstance.setOption(option, true)
}

// 挂载时初始化 ECharts 并绑定 ResizeObserver，防止窗口缩放或侧栏变化后甘特图裁剪变形
onMounted(() => {
  chartInstance = echarts.init(chartRef.value)
  renderChart()
  resizeObserver = new ResizeObserver(() => chartInstance?.resize())
  resizeObserver.observe(chartRef.value)
})

// 卸载前释放监听与图表实例，防止内存泄漏
onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  chartInstance?.dispose()
})

// 监听外部传入的任务、设备故障窗、扰动及仿真时钟变更，实时重绘
watch(
  () => [props.tasks, props.machines, props.affectedTaskIds, props.dimUnaffected, props.disturbanceTime, props.currentTime],
  renderChart,
  { deep: true }
)
</script>

<style scoped>
.gantt-wrapper {
  width: 100%;
}
</style>
