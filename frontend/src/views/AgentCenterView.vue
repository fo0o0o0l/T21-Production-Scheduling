<!-- 3. 多 Agent 协商中心页：展示四类实例化 Agent 状态与合同网消息时间轴日志
     调用方：src/router/index.js（/agents）。 -->
<template>
  <div>
    <!-- 上半区：四类实例化 Agent 状态卡片拓扑 -->
    <div class="t21-card" style="margin-bottom: 16px">
      <div class="t21-section-title">
        <span>四类实例化 Agent 运行状态（共 {{ store.agentStatuses.length }} 个）</span>
        <el-tag type="info">协议：合同网 CFP → PROPOSE → ACCEPT/REJECT</el-tag>
      </div>
      <div class="agent-grid">
        <div v-for="a in store.agentStatuses" :key="a.agent_id" class="agent-card">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px">
            <strong style="font-size: 13px">{{ a.agent_id }}</strong>
            <el-tag size="small" :type="roleColor(a.role)">{{ a.role }}</el-tag>
          </div>
          <div style="font-size: 12px; color: #475569">状态：{{ a.status }} | 活跃时钟：{{ a.last_active_time }} 分</div>
          <div style="font-size: 12px; color: #64748b; margin-top: 4px">{{ a.summary }}</div>
        </div>
      </div>
    </div>

    <!-- 下半区：合同网协商消息时间轴日志表（支持按原语筛选） -->
    <div class="t21-card">
      <div class="t21-section-title">
        <span>合同网协商消息日志（{{ filteredMessages.length }} 条）</span>
        <el-select v-model="typeFilter" placeholder="全部消息类型" clearable size="small" style="width: 160px">
          <el-option v-for="t in ['CFP', 'PROPOSE', 'ACCEPT', 'REJECT', 'INFORM', 'FAILURE']" :key="t" :label="t" :value="t" />
        </el-select>
      </div>
      <el-empty v-if="!filteredMessages.length" description="暂无协商日志，请先到「智能调度」页执行一次排程" />
      <el-table v-else :data="filteredMessages" size="small" border stripe max-height="380">
        <el-table-column prop="message_id" label="消息 ID" width="100" />
        <el-table-column prop="simulation_time" label="仿真分钟" width="90" />
        <el-table-column prop="sender" label="发送方" width="175" />
        <el-table-column prop="receiver" label="接收方" width="175" />
        <el-table-column label="消息类型" width="105">
          <template #default="{ row }">
            <el-tag size="small" :type="msgTagType(row.message_type)">{{ row.message_type }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="task_id" label="任务" width="80" />
        <el-table-column label="消息载荷" min-width="200">
          <template #default="{ row }">{{ JSON.stringify(row.payload) }}</template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useSystemStore } from '@/stores/systemStore'

const store = useSystemStore()
const typeFilter = ref('')

// 按消息类型下拉框过滤合同网协商记录；供日志表格绑定
const filteredMessages = computed(() => {
  const list = store.agentMessages || []
  if (!typeFilter.value) return list
  return list.filter((m) => m.message_type === typeFilter.value)
})

/** 将 Agent 角色映射为标签配色；供上方 Agent 状态卡片绑定调用。 */
function roleColor(role) {
  if (role === 'SCHEDULER') return 'primary'
  if (role === 'MATERIAL') return 'warning'
  if (role === 'DEVICE') return 'success'
  return 'info'
}

/** 将合同网消息原语（ACCEPT/REJECT/PROPOSE 等）映射为语义配色；供消息表格调用。 */
function msgTagType(type) {
  if (type === 'ACCEPT') return 'success'
  if (type === 'REJECT' || type === 'FAILURE') return 'danger'
  if (type === 'PROPOSE') return 'warning'
  return 'info'
}
</script>

<style scoped>
.agent-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
  gap: 10px;
}

.agent-card {
  border: 1px solid var(--t21-border);
  border-radius: 8px;
  padding: 10px 12px;
  background: #f8fafc;
}
</style>
