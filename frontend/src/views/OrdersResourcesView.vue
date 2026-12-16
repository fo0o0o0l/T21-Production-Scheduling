<!-- 2. 订单与资源管理页：查看订单列表、新增订单（对接 C 路由）、浏览工艺路线与非对称换型矩阵
     调用方：src/router/index.js（/orders）。 -->
<template>
  <div>
    <!-- 订单列表与状态筛选/新建按钮 -->
    <div class="t21-card" style="margin-bottom: 16px">
      <div class="t21-section-title">
        <span>生产订单列表（{{ filteredOrders.length }} 条）</span>
        <div style="display: flex; gap: 8px">
          <el-select v-model="statusFilter" placeholder="全部状态" clearable size="small" style="width: 140px">
            <el-option label="待排产" value="PENDING" />
            <el-option label="已排产" value="SCHEDULED" />
            <el-option label="生产中" value="PROCESSING" />
            <el-option label="已完成" value="COMPLETED" />
          </el-select>
          <el-button type="primary" size="small" @click="dialogVisible = true">新增订单</el-button>
        </div>
      </div>

      <el-table :data="filteredOrders" size="small" border stripe max-height="320">
        <el-table-column prop="order_id" label="订单编号" width="95" />
        <el-table-column prop="product_type" label="产品" width="75">
          <template #default="{ row }">产品 {{ row.product_type }}</template>
        </el-table-column>
        <el-table-column prop="quantity" label="批量(件)" width="85" />
        <el-table-column label="优先级" width="95">
          <template #default="{ row }">{{ priorityLabel(row.priority) }}</template>
        </el-table-column>
        <el-table-column prop="release_time" label="到达时间(分)" width="115" />
        <el-table-column prop="due_time" label="要求交期(分)" width="115" />
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <el-tag size="small" :type="orderTagType(row.status)">{{ formatOrderStatus(row.status) }}</el-tag>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 产品工艺路线 BOM 与序列相关换型矩阵展示 -->
    <div style="display: grid; grid-template-columns: 1.2fr 1fr; gap: 16px">
      <div class="t21-card">
        <h3 class="t21-section-title">产品工艺路线与技能/物料定额约束</h3>
        <el-table :data="store.resources.process_routes" size="small" border max-height="280">
          <el-table-column label="产品" width="75">
            <template #default="{ row }">产品 {{ row.product_type }}</template>
          </el-table-column>
          <el-table-column prop="sequence_no" label="顺序" width="60" />
          <el-table-column prop="process_id" label="工序" width="70" />
          <el-table-column prop="process_name" label="工序名称" min-width="95" />
          <el-table-column label="所需技能" width="105">
            <template #default="{ row }">{{ formatSkill(row.required_skill) }}</template>
          </el-table-column>
          <el-table-column label="单件物料需求" min-width="120">
            <template #default="{ row }">
              {{ (row.material_requirements || []).map((r) => `${r.material_id} × ${r.quantity_per_unit}`).join('、') }}
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div class="t21-card">
        <h3 class="t21-section-title">序列相关换型时间矩阵（分钟）</h3>
        <el-table :data="store.resources.changeover_rules" size="small" border max-height="280">
          <el-table-column prop="from_product" label="切换前产品" width="105" />
          <el-table-column prop="to_product" label="切换后产品" width="105" />
          <el-table-column prop="setup_time" label="换型耗时(分)" />
        </el-table>
      </div>
    </div>

    <!-- 新建订单弹窗（提交到成员 C 的 POST /api/v1/orders 接口） -->
    <el-dialog v-model="dialogVisible" title="新建生产订单" width="420px">
      <el-form :model="form" label-width="95px">
        <el-form-item label="产品类型">
          <el-select v-model="form.product_type" style="width: 100%">
            <el-option v-for="p in ['A', 'B', 'C', 'D']" :key="p" :label="`产品 ${p}`" :value="p" />
          </el-select>
        </el-form-item>
        <el-form-item label="订单批量">
          <el-input-number v-model="form.quantity" :min="1" :max="100" />
        </el-form-item>
        <el-form-item label="优先级">
          <el-select v-model="form.priority" style="width: 100%">
            <el-option label="1 - 普通" :value="1" />
            <el-option label="2 - 重要" :value="2" />
            <el-option label="3 - 加急" :value="3" />
          </el-select>
        </el-form-item>
        <el-form-item label="释放时间">
          <el-input-number v-model="form.release_time" :min="0" :step="10" />
        </el-form-item>
        <el-form-item label="要求交期">
          <el-input-number v-model="form.due_time" :min="10" :step="20" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="submitOrder">确认创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { t21Api } from '@/api/t21Api'
import { useSystemStore } from '@/stores/systemStore'
import { formatOrderStatus, formatSkill } from '@/utils/labels'

const store = useSystemStore()
const statusFilter = ref('')
const dialogVisible = ref(false)
const form = reactive({
  product_type: 'A',
  quantity: 10,
  priority: 2,
  release_time: 0,
  due_time: 200
})

// 保持要求交期不早于到达时间，避免提交时报 422 校验错误
watch(
  () => form.release_time,
  (val) => {
    if (form.due_time < val + 20) form.due_time = val + 60
  }
)

// 按下拉框选中的订单状态实时过滤订单表格；供 el-table 绑定
const filteredOrders = computed(() => {
  const list = store.simulationState.orders || []
  if (!statusFilter.value) return list
  return list.filter((o) => o.status === statusFilter.value)
})

function priorityLabel(p) {
  if (p === 3) return '3 - 加急'
  if (p === 2) return '2 - 重要'
  return '1 - 普通'
}

function orderTagType(s) {
  if (s === 'COMPLETED') return 'success'
  if (s === 'PROCESSING') return 'warning'
  if (s === 'SCHEDULED') return 'primary'
  return 'info'
}

/** 提交新建订单请求至 /api/v1/orders 并刷新全局总览。 */
async function submitOrder() {
  if (form.due_time < form.release_time) {
    ElMessage.warning('要求交期不能早于到达时间')
    return
  }
  try {
    await t21Api.createOrder({ ...form })
    ElMessage.success('订单已创建并同步至产线')
    dialogVisible.value = false
    await store.fetchOverview()
  } catch (err) {
    ElMessage.error(err.message)
  }
}
</script>
