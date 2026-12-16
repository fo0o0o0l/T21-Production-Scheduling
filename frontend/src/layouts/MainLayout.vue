<!-- 清爽明亮工业控制台主布局（深蓝侧边栏 + 顶栏仿真时钟/WS 状态 + 过渡引擎横幅）
     调用方：src/App.vue。 -->
<template>
  <div class="layout-shell">
    <!-- 左侧深蓝导航栏：品牌标识 + 5 大功能页入口 + 底部实时仿真时钟与 WS 连接灯 -->
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-badge">T21</div>
        <div>
          <div class="brand-title">数字孪生调度平台</div>
          <div class="brand-sub">多智能体协同控制中心</div>
        </div>
      </div>

      <nav class="nav-menu">
        <router-link
          v-for="item in navItems"
          :key="item.path"
          :to="item.path"
          class="nav-item"
          active-class="is-active"
        >
          <span>{{ item.label }}</span>
        </router-link>
      </nav>

      <div class="sidebar-footer">
        <div>当前仿真时钟：<strong>{{ store.simulationState.simulation_time.toFixed(1) }}</strong> 分钟</div>
        <div class="ws-line">
          <span>实时通信：</span>
          <el-tag size="small" :type="wsTagType">{{ wsLabel }}</el-tag>
        </div>
      </div>
    </aside>

    <!-- 右侧主工作区：顶部状态横幅 + 全局异常提示 + 子页面路由视图 -->
    <main class="main-area">
      <header class="topbar">
        <div class="page-title">{{ currentTitle }}</div>
        <div class="topbar-right">
          <el-tag v-if="store.dataMode === 'adapter_preview'" type="warning" effect="plain">
            联调过渡引擎（读取真实 SQLite，待 B/C/D 合入后无缝切换）
          </el-tag>
          <el-tag v-else type="success" effect="plain">真实仿真引擎运行中</el-tag>
          <el-button size="small" @click="store.fetchOverview" :loading="store.loading">刷新状态</el-button>
          <el-button size="small" type="danger" plain @click="handleFactoryReset" :loading="store.loading">
            恢复初始数据
          </el-button>
        </div>
      </header>

      <div class="content-body">
        <el-alert
          v-if="store.errorMessage"
          :title="store.errorMessage"
          type="error"
          show-icon
          closable
          style="margin-bottom: 12px"
          @close="store.errorMessage = ''"
        />
        <router-view :key="store.resetVersion" />
      </div>
    </main>
  </div>
</template>

<script setup>
import { computed, onMounted } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useSystemStore } from '@/stores/systemStore'

const route = useRoute()
const store = useSystemStore()

const navItems = [
  { path: '/monitor', label: '1. 产线数字孪生监控' },
  { path: '/orders', label: '2. 订单与资源管理' },
  { path: '/agents', label: '3. 多智能体协同中心' },
  { path: '/scheduling', label: '4. 智能调度与实时重调度' },
  { path: '/experiments', label: '5. 实验对比分析' }
]

// 根据当前路由 meta.title 动态更新顶栏标题；供模板顶栏绑定使用
const currentTitle = computed(() => route.meta?.title || '控制台')

// 将 WebSocket 连接状态映射为 Element Plus Tag 颜色；供侧边栏状态灯使用
const wsTagType = computed(() => {
  if (store.wsStatus === 'connected') return 'success'
  if (store.wsStatus === 'connecting') return 'warning'
  return 'danger'
})

// 将实时推送连接状态映射为中文文本；供侧边栏状态灯使用
const wsLabel = computed(() => {
  if (store.wsStatus === 'connected') return '实时推送正常'
  if (store.wsStatus === 'connecting') return '连接中'
  return '已断开'
})

// 确认后清空历史业务数据并恢复为初始 15 订单基准状态
async function handleFactoryReset() {
  try {
    await ElMessageBox.confirm(
      '将恢复为初始 15 个基准订单与空闲产线，并清空历史排产方案、扰动事件、智能体日志和对比实验记录，确定继续吗？',
      '恢复初始数据',
      {
        type: 'warning',
        confirmButtonText: '确定恢复',
        cancelButtonText: '取消'
      }
    )
  } catch {
    return
  }

  try {
    await store.factoryReset()
    ElMessage.success('已恢复初始基准数据')
  } catch (err) {
    ElMessage.error(err.message || '恢复初始数据失败')
  }
}

// 页面首次挂载时建立 WS 长连接并拉取一次全量初始数据
onMounted(() => {
  store.initWebSocket()
  store.fetchOverview()
})
</script>

<style scoped>
.layout-shell {
  display: flex;
  height: 100vh;
  overflow: hidden;
}

.sidebar {
  width: 248px;
  background: var(--t21-sidebar);
  color: #e2e8f0;
  display: flex;
  flex-direction: column;
  padding: 18px 14px;
  flex-shrink: 0;
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 8px 18px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.12);
}

.brand-badge {
  width: 36px;
  height: 36px;
  border-radius: 8px;
  background: #2563eb;
  color: #fff;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
}

.brand-title {
  font-size: 15px;
  font-weight: 700;
  color: #fff;
}

.brand-sub {
  font-size: 11px;
  color: #94a3b8;
}

.nav-menu {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 16px;
}

.nav-item {
  display: block;
  padding: 10px 12px;
  border-radius: 8px;
  color: #cbd5e1;
  text-decoration: none;
  font-size: 14px;
  transition: all 0.15s ease;
}

.nav-item:hover {
  background: rgba(255, 255, 255, 0.08);
  color: #fff;
}

.nav-item.is-active {
  background: var(--t21-sidebar-active);
  color: #fff;
  font-weight: 600;
}

.sidebar-footer {
  border-top: 1px solid rgba(255, 255, 255, 0.12);
  padding-top: 12px;
  font-size: 12px;
  color: #cbd5e1;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.ws-line {
  display: flex;
  align-items: center;
  gap: 6px;
}

.main-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
  overflow: hidden;
}

.topbar {
  height: 56px;
  background: #ffffff;
  border-bottom: 1px solid var(--t21-border);
  padding: 0 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-shrink: 0;
}

.page-title {
  font-size: 17px;
  font-weight: 700;
}

.topbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.content-body {
  flex: 1;
  overflow-y: auto;
  padding: 18px 20px;
}
</style>
