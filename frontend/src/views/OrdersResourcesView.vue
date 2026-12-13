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
            <el-option label="PENDING" value="PENDING" />
            <el-option label="SCHEDULED" value="SCHEDULED" />
            <el-option label="PROCESSING" value="PROCESSING" />
            <el-option label="COMPLETED" value="COMPLETED" />
          </el-select>
          <el-button type="primary" size="small" @click="dialogVisible = true">新增订单</el-button>
        </div>
      </div>

      <el-table :data="filteredOrders" size="small" border stripe max-height="320">
        <el-table-column prop="order_id" label="订单 ID" width="95" />
        <el-table-column prop="product_type" label="产品" width="75" />
        <el-table-column prop="quantity" label="批量" width="80" />
        <el-table-column prop="priority" label="优先级" width="85" />
        <el-table-column prop="release_time" label="释放时间(分)" width="115" />
        <el-table-column prop="due_time" label="交期(分)" width="105" />
        <el-table-column prop="status" label="状态" width="120" />
      </el-table>
    </div>

    <!-- 产品工艺路线 BOM 与序列相关换型矩阵展示 -->
    <div style="display: grid; grid-template-columns: 1.2fr 1fr; gap: 16px">
      <div class="t21-card">
        <h3 class="t21-section-title">产品工艺路线与技能/BOM 约束</h3>
        <el-table :data="store.resources.process_routes" size="small" border max-height="280">
          <el-table-column prop="product_type" label="产品" width="65" />
          <el-table-column prop="sequence_no" label="顺序" width="65" />
          <el-table-column prop="process_id" label="工序" width="75" />
          <el-table-column prop="process_name" label="名称" min-width="100" />
          <el-table-column prop="required_skill" label="技能" width="125" />
          <el-table-column label="单件物料需求" min-width="120">
            <template #default="{ row }">
              {{ (row.material_requirements || []).map((r) => `${r.material_id}*${r.quantity_per_unit}`).join(', ') }}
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
import { computed, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { t21Api } from '@/api/t21Api'
import { useSystemStore } from '@/stores/systemStore'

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

// 按下拉框选中的订单状态实时过滤订单表格；供 el-table 绑定
const filteredOrders = computed(() => {
  const list = store.simulationState.orders || []
  if (!statusFilter.value) return list
  return list.filter((o) => o.status === statusFilter.value)
})

/** 提交新建订单请求；若成员 C 的 /orders 路由尚未合入 dev（返回 404），友好引导改用「插单扰动」体验。 */
async function submitOrder() {
  try {
    await t21Api.createOrder({ ...form })
    ElMessage.success('订单已创建')
    dialogVisible.value = false
    await store.fetchOverview()
  } catch (err) {
    if (err.status === 404) {
      ElMessage.warning('成员 C 的 POST /api/v1/orders 路由尚未合入 dev；你可在「智能调度」页直接用「插单扰动」体验动态加单')
    } else {
      ElMessage.error(err.message)
    }
  }
}
</script>
