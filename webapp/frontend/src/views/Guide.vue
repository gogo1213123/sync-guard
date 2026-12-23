<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>使用指南</h2>
        <div class="desc">{{ visibleModules.length }} 个入口怎么分工、按什么顺序用、界面上的词怎么理解</div>
      </div>
      <el-button @click="router.push('/')">回到首页</el-button>
    </div>

    <el-card shadow="never" class="blk">
      <template #header>
        <div class="chd"><b>三分钟上手</b><span class="hint">按顺序点一遍就懂了</span></div>
      </template>
      <div class="steps">
        <router-link v-for="(s, i) in steps" :key="s.to" :to="s.to" class="step">
          <span class="num">{{ i + 1 }}</span>
          <span class="st-text">
            <b>{{ s.title }}</b>
            <span>{{ s.desc }}</span>
          </span>
          <el-icon class="st-go" :size="14"><ArrowRight /></el-icon>
        </router-link>
      </div>
    </el-card>

    <el-card shadow="never" class="blk">
      <template #header>
        <div class="chd">
          <b>入口与页面</b>
          <span class="hint">{{ visibleModules.length }} 个入口 · {{ pageCount }} 个页面</span>
        </div>
      </template>
      <el-table :data="moduleRows" size="small">
        <el-table-column label="入口" width="130">
          <template #default="{ row }">
            <span class="mod-name">
              <span class="mod-ic"><el-icon :size="13"><component :is="row.icon" /></el-icon></span>
              {{ row.label }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="包含页面" min-width="420">
          <template #default="{ row }">
            <div class="page-chips">
              <router-link v-for="it in row.items" :key="it.path" :to="it.path" class="page-chip">{{ it.label }}</router-link>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="desc" label="干什么用" min-width="260" />
      </el-table>
    </el-card>

    <el-card shadow="never" class="blk">
      <template #header>
        <div class="chd"><b>名词解释</b><span class="hint">界面上的词是什么意思</span></div>
      </template>
      <el-table :data="terms" size="small">
        <el-table-column prop="w" label="词" width="110" />
        <el-table-column prop="d" label="意思" />
      </el-table>
    </el-card>

    <el-card shadow="never" class="blk">
      <template #header>
        <div class="chd"><b>常见任务</b><span class="hint">从入口直达具体页面</span></div>
      </template>
      <div class="tasks">
        <div v-for="t in tasks" :key="t.t" class="task">
          <b>{{ t.t }}</b>
          <span>{{ t.d }}</span>
        </div>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { computed, type Component } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight } from '@element-plus/icons-vue'
import { flatPages, modules, type NavItem } from '@/nav'
import { useAuth } from '@/stores/auth'

interface ModuleRow {
  key: string
  label: string
  icon: Component
  items: NavItem[]
  desc: string
}

const router = useRouter()
const auth = useAuth()

const MODULE_DESC: Record<string, string> = {
  home: '先看连接数、作业数、最近批次和写入量，再进入常用任务',
  dev: '从工作流 DAG、指标三件套和字段映射开始配置数据加工',
  integ: '管数据源，预检并运行同步作业，跟踪批次、定时任务与队列',
  asset: '理解数仓结构、血缘与分层，检查质量、标准与安全',
  svc: '面向业务取数与固定报表，只读访问，不修改数据库',
  admin: '平台账号与角色管理（仅管理员可见）'
}

const visibleModules = computed(() =>
  modules
    .map(m => ({ ...m, items: m.items.filter(it => !it.admin || auth.isAdmin) }))
    .filter(m => m.items.length > 0)
)

const moduleRows = computed<ModuleRow[]>(() =>
  visibleModules.value.map(m => ({
    key: m.key,
    label: m.label,
    icon: m.icon,
    items: m.items,
    desc: MODULE_DESC[m.key] || ''
  }))
)

const pageCount = computed(() => flatPages(auth.isAdmin).length)

const steps = [
  { to: '/', title: '首页', desc: '先看全貌：连接数 / 作业配置 / 最近批次 / 最近写入行数，再按常用入口进入具体页面' },
  { to: '/jobs', title: '作业', desc: '在「集成与运维 → 作业」选一个作业，先「预检」再「运行」；只读账号按钮是灰的' },
  { to: '/runs', title: '运行记录', desc: '在「集成与运维 → 运行记录」看批次 / 分片 / 四层对账；对不上就点「立即对账」' },
  { to: '/quality', title: '数据质量', desc: '在「资产与治理 → 数据质量」跑质量规则，看 PASS / WARN / FAIL；跑批成功 ≠ 数据合规' },
  { to: '/query', title: '数据查询', desc: '在「数据服务 → 数据查询」登录连接 → 选表 → 勾字段 → 只读取数（最多 1000 行）' }
]

const terms = [
  { w: '作业', d: 'jobs/*.yaml 里的一条配置：把源表搬到目标表（或做映射 / 指标 / 聚合）。工作台上一个方块 = 一个作业' },
  { w: '工作流', d: '一组被同一张表串起来的作业（上游作业的目标表 = 下游作业的源表），系统按连通关系自动归并' },
  { w: '批次', d: '一次作业运行的编号（如 B20261222T…），在「运行记录」里按批次查' },
  { w: '分片', d: '大表按 shard 列切成多片，可用 --workers 多进程抢占并行' },
  { w: '四层对账', d: '源行数 / 目标行数 / 去重行数 / 业务键差集，四层都平才算同步成功' },
  { w: '数据分层', d: '接口层（源表）→ 存储层（dwd_*）→ 轻度 / 融合 / 中度中间层 → 企业模型（dm_*）→ 信息子层（crf_*）' },
  { w: '映射', d: '字段级规格（源列 → 目标列、类型、码值），也是一种作业类型' },
  { w: '指标', d: '规则表里定义的 CRF 字段：按匹配条件取值列 → 落到 crf_* 表（指标开发作业）' },
  { w: '聚合', d: '企业模型：group_by 维度 + count / sum / avg / min / max，重跑幂等' },
  { w: '质量规则', d: 'not_null / domain / range / unique 四类校验，结果是 PASS / WARN / FAIL' },
  { w: '码表', d: '国标码值表（如 GB/T 2261 性别），用来校验字段取值是否符合标准' }
]

const tasks = [
  { t: '新增一个同步作业', d: '在 jobs/ 新建 yaml（照 README「三分钟验证」）→「集成与运维 → 作业」预检 → 运行 →「集成与运维 → 运行记录」对账；「数据开发 → 开发工作台」会自动多出一个方块' },
  { t: '开发一个指标', d: '「数据开发 → 指标开发」选作业 → 更新规则表 xlsx → 生成三件套 → 装载 → 校验' },
  { t: '排一次错', d: '「集成与运维 → 运行记录」看四层对账 →「资产与治理 → 数据质量」跑规则 →「资产与治理 → 元数据」看血缘 / 元数据 →「资产与治理 → 安全管理」看脱敏' },
  { t: '查数或看报表', d: '「数据服务 → 数据查询」选表勾字段只读取数；固定展示到「数据服务 → 数据报表」看图表和明细' }
]
</script>

<style scoped>
.blk {
  margin-bottom: 14px;
}

.chd {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.hint {
  color: var(--sg-muted);
  font-size: 12px;
}

.steps {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(330px, 1fr));
  gap: 10px;
}

.step {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border: 1px solid var(--sg-line);
  border-radius: 12px;
  background: var(--sg-panel-2);
  color: var(--sg-text);
  text-decoration: none;
  transition: border-color .15s ease, box-shadow .15s ease, transform .15s ease;
}

.step:hover {
  border-color: var(--sg-primary);
  box-shadow: var(--sg-shadow);
  transform: translateY(-1px);
}

.num {
  width: 26px;
  height: 26px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 8px;
  background: var(--sg-grad-primary);
  color: #fff;
  font-size: 13px;
  font-weight: 700;
}

.st-text {
  min-width: 0;
  display: flex;
  flex-direction: column;
  line-height: 1.4;
}

.st-text b {
  font-size: 13.5px;
}

.st-text span {
  color: var(--sg-muted);
  font-size: 12px;
}

.st-go {
  flex: none;
  margin-left: auto;
  color: var(--sg-muted);
}

.step:hover .st-go {
  color: var(--sg-primary);
}

.mod-name {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-weight: 600;
}

.mod-ic {
  width: 22px;
  height: 22px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 6px;
  background: var(--sg-primary-soft);
  color: var(--sg-primary);
}

.page-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.page-chip {
  padding: 2px 8px;
  border: 1px solid var(--sg-line);
  border-radius: 6px;
  background: var(--sg-panel-2);
  color: var(--sg-text-2);
  font-size: 12px;
  line-height: 1.65;
  text-decoration: none;
  transition: border-color .15s ease, color .15s ease, background .15s ease;
}

.page-chip:hover {
  border-color: var(--sg-primary);
  background: var(--sg-primary-soft);
  color: var(--sg-primary);
}

.tasks {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.task {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 9px 12px;
  border: 1px solid var(--sg-line);
  border-radius: 10px;
  background: var(--sg-panel-2);
}

.task b {
  font-size: 13px;
}

.task span {
  color: var(--sg-text-2);
  font-size: 12.5px;
}
</style>