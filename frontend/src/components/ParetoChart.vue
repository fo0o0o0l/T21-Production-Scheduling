<!-- ECharts Pareto 前沿交互散点图（点击非支配点可预览不同目标权衡方案）
     调用方：SchedulingConsoleView.vue。 -->
<template>
  <div ref="chartRef" style="width: 100%; height: 300px"></div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'

const props = defineProps({
  points: { type: Array, default: () => [] },
  activePointId: { type: String, default: null }
})

const emit = defineEmits(['select-point'])
const chartRef = ref(null)
let chartInstance = null
let resizeObserver = null

/**
 * 渲染 Pareto 前沿散点图（X 轴交付率、Y 轴利用率、气泡大小反比于换型次数）；
 * 由 onMounted 与 watch 在 points 或 activePointId 变更时调用。
 */
function renderChart() {
  if (!chartInstance) return
  const seriesData = props.points.map((pt) => {
    const o = pt.objectives
    const isActive = pt.point_id === props.activePointId
    return {
      value: [o.on_time_delivery_rate, o.machine_utilization, o.changeover_count, o.makespan],
      pointId: pt.point_id,
      rawPoint: pt,
      symbolSize: isActive ? 22 : Math.max(12, 20 - o.changeover_count),
      itemStyle: {
        color: isActive ? '#dc2626' : '#2563eb',
        borderColor: '#ffffff',
        borderWidth: 2
      }
    }
  })

  chartInstance.setOption(
    {
      tooltip: {
        trigger: 'item',
        formatter: (p) => {
          const [onTime, util, changeovers, makespan] = p.data.value
          return [
            `<b>Pareto 解 ${p.data.pointId}</b>（点击切换预览）`,
            `按期交付率：${onTime}%`,
            `设备利用率：${util}%`,
            `换型次数：${changeovers} 次`,
            `最大完工时间：${makespan} 分钟`
          ].join('<br/>')
        }
      },
      grid: { left: 56, right: 24, top: 24, bottom: 42 },
      xAxis: {
        type: 'value',
        name: '按期交付率 (%)',
        nameLocation: 'middle',
        nameGap: 25,
        splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } }
      },
      yAxis: {
        type: 'value',
        name: '设备利用率 (%)',
        splitLine: { lineStyle: { color: '#e2e8f0', type: 'dashed' } }
      },
      series: [
        {
          type: 'scatter',
          data: seriesData
        }
      ]
    },
    true
  )
}

// 初始化 ECharts 散点图并监听点击事件，点击非支配点时向上抛出 select-point 切换主甘特图预览
onMounted(() => {
  chartInstance = echarts.init(chartRef.value)
  chartInstance.on('click', (params) => {
    if (params.data?.rawPoint) {
      emit('select-point', params.data.rawPoint)
    }
  })
  renderChart()
  resizeObserver = new ResizeObserver(() => chartInstance?.resize())
  resizeObserver.observe(chartRef.value)
})

// 销毁 ResizeObserver 与 ECharts 实例
onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  chartInstance?.dispose()
})

// 监听前沿解集或当前高亮解变化并刷新散点颜色/尺寸
watch(() => [props.points, props.activePointId], renderChart, { deep: true })
</script>
