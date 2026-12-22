<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>使用指南</h2>
        <div class="desc">sync-guard 是什么、按什么顺序用、界面上的词怎么理解</div>
      </div>
      <el-button @click="router.push('/')">回到总览</el-button>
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
        <div class="chd"><b>模块地图</b><span class="hint">8 个模块 · 15 个页面</span></div>
      </template>
      <el-table :data="modules" size="small">
        <el-table-column prop="mod" label="模块" width="110" />
        <el-table-column prop="page" label="页面" width="140">
          <template #default="{ row }"><span class="mono">{{ row.page }}</span></template>
        </el-table-column>
        <el-table-column prop="desc" label="干什么用" />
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
        <div class="chd"><b>常见任务</b></div>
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
import { useRouter } from 'vue-router'
import { ArrowRight } from '@element-plus/icons-vue'

const router = useRouter()

const steps = [
  { to: '/', title: '总览', desc: '先看全貌：连接数 / 作业数 / 最近批次，下方 6 个快捷入口直达常用页' },
  { to: '/connections', title: '连接', desc: '登记数据源：只存 host / 端口 / 库 / 用户，密码在测试或执行时才输入、不落盘' },
  { to: '/jobs', title: '作业', desc: '选一个作业，先「预检」再「运行」；只读账号按钮是灰的' },
  { to: '/runs', title: '运行记录', desc: '看批次 / 分片 / 四层对账；对不上就点「立即对账」' },
  { to: '/studio', title: '开发工作台', desc: '看工作流 DAG：左边选工作流 → 中间看作业依赖 → 点作业看右侧属性和最近运行' },
  { to: '/quality', title: '数据质量', desc: '跑质量规则，看 PASS / WARN / FAIL；下面还有接口质量校验' }
]

const modules = [
  { mod: '总览', page: '总览', desc: '连接数 / 作业数 / 最近批次 + 6 个快捷入口' },
  { mod: '数据开发', page: '开发工作台', desc: '工作流 DAG：左选工作流、中间看作业依赖、右边看属性 / 流向 / 最近运行' },
  { mod: '数据开发', page: '指标开发', desc: '规则表 xlsx → 探查 / 提取 / 方案 三件套 → 装载 → 校验' },
  { mod: '数据开发', page: '映射', desc: '字段映射规格：校验 / 生成建表 DDL / 按映射同步' },
  { mod: '数据集成', page: '连接', desc: '数据源连接档案（密码不落盘）' },
  { mod: '数据集成', page: '作业', desc: 'jobs/*.yaml 里的同步 / 映射 / 指标 / 聚合作业：预检 → 运行' },
  { mod: '运维中心', page: '运行记录', desc: '批次详情：指标 / 分片 / 四层对账 / 立即对账' },
  { mod: '运维中心', page: '作业调度', desc: 'cron 定时跑作业 + 调度运行记录' },
  { mod: '数据地图', page: '数仓目录', desc: '表 / 字段 / 注释覆盖 / 结构快照与漂移' },
  { mod: '数据地图', page: '元数据', desc: '血缘关系分析 / 指标算法分析 / 数据存储周期分析' },
  { mod: '数据地图', page: '数据分层', desc: '接口层 → 存储层 → 轻度 / 融合 / 中度 → 企业模型 → 信息子层' },
  { mod: '数据质量', page: '数据质量', desc: '质量规则（not_null / domain / range / unique）+ 接口质量校验' },
  { mod: '数据质量', page: '数据标准', desc: '国标码表 / 字段标准覆盖率 / 码表校验' },
  { mod: '安全中心', page: '安全管理', desc: '字段分级分类（L1~L4）+ 脱敏样例' },
  { mod: '数据服务', page: '数据查询', desc: '登录连接 → 选表 → 勾字段 → 只读取数（最多 1000 行）' }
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
  { t: '新增一个同步作业', d: '在 jobs/ 新建 yaml（照 README「三分钟验证」）→「作业」页预检 → 运行 →「运行记录」对账；「开发工作台」会自动多出一个方块' },
  { t: '开发一个指标', d: '「指标开发」选作业 → 更新规则表 xlsx → 生成三件套 → 装载 → 校验' },
  { t: '排一次错', d: '「运行记录」看四层对账 →「数据质量」跑规则 →「数据地图」看血缘 / 元数据 →「安全中心」看脱敏' }
]
</script>

<style scoped>
.blk { margin-bottom: 14px; }
.chd { display: flex; align-items: baseline; gap: 10px; }
.hint { color: var(--sg-muted); font-size: 12px; }

.steps { display: grid; grid-template-columns: repeat(auto-fit, minmax(330px, 1fr)); gap: 10px; }
.step {
  display: flex; align-items: center; gap: 12px; padding: 10px 12px;
  border: 1px solid var(--sg-line); border-radius: 12px; background: var(--sg-panel-2);
  text-decoration: none; color: var(--sg-text);
  transition: border-color .15s ease, box-shadow .15s ease, transform .15s ease;
}
.step:hover { border-color: var(--sg-primary); box-shadow: var(--sg-shadow); transform: translateY(-1px); }
.num {
  width: 26px; height: 26px; border-radius: 8px; flex: none;
  display: grid; place-items: center; color: #fff; font-weight: 700; font-size: 13px;
  background: var(--sg-grad-primary);
}
.st-text { display: flex; flex-direction: column; min-width: 0; line-height: 1.4; }
.st-text b { font-size: 13.5px; }
.st-text span { font-size: 12px; color: var(--sg-muted); }
.st-go { margin-left: auto; color: var(--sg-muted); flex: none; }
.step:hover .st-go { color: var(--sg-primary); }

.tasks { display: flex; flex-direction: column; gap: 10px; }
.task { display: flex; flex-direction: column; gap: 2px; padding: 9px 12px; border: 1px solid var(--sg-line); border-radius: 10px; background: var(--sg-panel-2); }
.task b { font-size: 13px; }
.task span { font-size: 12.5px; color: var(--sg-text-2); }
</style>
