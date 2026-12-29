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
        <div class="chd"><b>四步完成一次同步</b><span class="hint">按顺序点一遍就懂了</span></div>
      </template>
      <div class="steps">
        <router-link v-for="(s, i) in steps" :key="s.to + s.title" :to="s.to" class="step">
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
            <router-link :to="row.items[0]?.path || '/'" class="mod-name">
              <span class="mod-ic"><el-icon :size="13"><component :is="row.icon" /></el-icon></span>
              {{ row.label }}
            </router-link>
          </template>
        </el-table-column>
        <el-table-column label="包含页面" min-width="420">
          <template #default="{ row }">
            <div class="page-chips">
              <router-link v-for="it in row.items" :key="it.path" :to="it.path" class="page-chip">{{ it.label }}</router-link>
              <span v-for="group in row.groups" :key="group.key" class="adv-group" :title="group.desc">
                <span class="adv-label">{{ group.label }}</span>
                <router-link v-for="it in group.items" :key="it.path" :to="it.path" class="page-chip">{{ it.label }}</router-link>
              </span>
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
import {
  advancedGroups,
  flatPages,
  modules,
  type AdvancedGroup,
  type NavItem
} from '@/nav'
import { useAuth } from '@/stores/auth'

interface ModuleRow {
  key: string
  label: string
  icon: Component
  items: NavItem[]
  groups: AdvancedGroup[]
  desc: string
}

const router = useRouter()
const auth = useAuth()

const MODULE_DESC: Record<string, string> = {
  home: '先看产品目标与同步流程，再查看连接、作业和最近同步状态',
  sync: '日常同步主链路：选作业、预检、运行、看批次，并管理数据连接',
  asset: '查看目标库的表结构与字段，按规则检查数据质量',
  more: '按需进入数据开发、运维调度、数据治理、数据服务和系统管理'
}

const visibleModules = computed(() =>
  modules
    .filter(m => !m.admin || auth.isAdmin)
    .map(m => ({ ...m, items: m.items.filter(it => !it.admin || auth.isAdmin) }))
    .filter(m => m.items.length > 0)
)

const visibleGroups = computed<AdvancedGroup[]>(() =>
  advancedGroups
    .filter(group => !group.admin || auth.isAdmin)
    .map(group => ({
      ...group,
      items: group.items.filter(item => !item.admin || auth.isAdmin)
    }))
    .filter(group => group.items.length > 0)
)

const moduleRows = computed<ModuleRow[]>(() =>
  visibleModules.value.map(m => ({
    key: m.key,
    label: m.label,
    icon: m.icon,
    items: m.items,
    groups: m.key === 'more' ? visibleGroups.value : [],
    desc: MODULE_DESC[m.key] || ''
  }))
)

const pageCount = computed(() => flatPages(auth.isAdmin).length)

const steps = [
  { to: '/jobs', title: '选择作业', desc: '在「同步作业 → 作业」确认源表、目标表与写模式；只读账号的操作按钮会禁用' },
  { to: '/jobs', title: '预检', desc: '检查连接、表结构、字段与写入权限，确认预检结果后再运行' },
  { to: '/jobs', title: '运行同步', desc: '按分片执行并记录批次；中断后可断点续跑，必要时按批次回滚' },
  { to: '/runs', title: '对账', desc: '在「运行记录」查看源/目标行数、业务键差集与内容指纹，对不上可立即对账' }
]

const terms = [
  { w: '作业', d: '用户作业目录（SYNCGUARD_HOME/jobs）里的一条配置：把源表同步到目标表，或做字段映射 / 指标 / 聚合 / 关联。工作台上一个方块 = 一个作业' },
  { w: '工作流', d: '一组被同一张表串起来的作业（上游作业的目标表 = 下游作业的源表），系统按连通关系自动归并' },
  { w: '批次', d: '一次作业运行的编号（如 B20261222T…），在「运行记录」里按批次查' },
  { w: '分片', d: '大表按 shard 列切成多片，可用 --workers 多进程抢占并行' },
  { w: '断点续跑', d: '运行中断后再次执行，已提交的分片不会重复写入，只继续完成剩余分片' },
  { w: '四层对账', d: '提交状态 / 源目标行数 / 业务键差集 / 内容指纹四层核对，四层都平才算同步成功' },
  { w: '回滚', d: '按批次撤销写入；覆盖写会借助覆盖前镜像还原旧值，而不只是删掉本批数据' },
  { w: '数据分层', d: '接口层（源表）→ 存储层（dwd_*）→ 轻度 / 融合 / 中度中间层 → 企业模型（dm_*）→ 信息子层（crf_*）' },
  { w: '映射', d: '字段级规格（源列 → 目标列、类型、码值），也是一种作业类型' },
  { w: '指标', d: '规则表里定义的 CRF 字段：按匹配条件取值列 → 落到 crf_* 表（指标开发作业）' },
  { w: '聚合', d: '企业模型：group_by 维度 + count / sum / avg / min / max，重跑幂等' },
  { w: '质量规则', d: 'not_null / domain / range / unique 四类校验，结果是 PASS / WARN / FAIL' },
  { w: '码表', d: '国标码值表（如 GB/T 2261 性别），用来校验字段取值是否符合标准' }
]

const tasks = [
  { t: '新增一个同步作业', d: '「同步作业 → 作业」点「新建作业」选择源/目标连接和字段 → 预检 → 初始化（可选）→ 运行 →「运行记录」对账；「更多功能 → 开发工作台」会自动多出一个方块，在那里可以直接预检/运行、按依赖顺序跑整条工作流' },
  { t: '开发一个指标', d: '「更多功能 → 数据开发 → 指标开发」选作业 → 更新规则表 xlsx → 生成三件套 → 装载 → 校验' },
  { t: '排一次错', d: '「同步作业 → 运行记录」看四层对账 →「数据资产 → 数据质量」跑规则 →「更多功能 → 数据治理 → 元数据 / 安全管理」看血缘与脱敏' },
  { t: '查数或看报表', d: '「更多功能 → 数据服务 → 数据查询」选表勾字段只读取数；固定展示到「数据报表」看图表和明细' }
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
  grid-template-columns: repeat(2, minmax(0, 1fr));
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

.step:focus-visible,
.mod-name:focus-visible,
.page-chip:focus-visible {
  outline: 2px solid var(--sg-primary);
  outline-offset: 2px;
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
  gap: 2px;
  line-height: 1.45;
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
  color: var(--sg-text);
  font-weight: 600;
  text-decoration: none;
}

.mod-name:hover {
  color: var(--sg-primary);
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
  align-items: center;
  gap: 5px 8px;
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

.adv-group {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  padding-right: 8px;
  border-right: 1px solid var(--sg-line);
}

.adv-group:last-child {
  padding-right: 0;
  border-right: 0;
}

.adv-label {
  color: var(--sg-muted);
  font-size: 11px;
  white-space: nowrap;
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
  line-height: 1.55;
}

@media (max-width: 860px) {
  .steps {
    grid-template-columns: 1fr;
  }
}
</style>
