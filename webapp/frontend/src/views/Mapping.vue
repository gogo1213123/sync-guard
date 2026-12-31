<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>字段映射</h2>
        <div v-if="!isDesign" class="desc">映射规格：源字段 → 目标字段（直取 / 常量 / 拼接），可加类型转换与码值映射</div>
        <div v-else class="desc">把左侧「源字段」拖到右侧目标行（或先点源字段再点目标行），配好类型 / 主键 / 码值映射后保存</div>
      </div>
      <div class="toolbar">
        <template v-if="!isDesign">
          <el-select v-model="job" style="width: 260px" placeholder="选择映射规格" @change="onJobChange">
            <el-option v-for="j in jobs" :key="j.id" :label="j.id" :value="j.id" />
          </el-select>
          <el-button :loading="loading" @click="refreshView">刷新</el-button>
          <el-tooltip :disabled="auth.canOperate" content="只读账号不能新建映射" placement="bottom">
            <span class="head-action">
              <el-button type="primary" :disabled="!auth.canOperate" @click="openCreate">
                <el-icon class="btn-icon"><Plus /></el-icon>新建映射
              </el-button>
            </span>
          </el-tooltip>
        </template>
        <template v-else>
          <span v-if="editing" class="editing-label">正在编辑 <b class="mono">{{ dName }}</b></span>
          <el-button :disabled="saving" @click="backToView">返回</el-button>
        </template>
      </div>
    </div>

    <!-- ============ 查看模式：规格详情 + 校验 / DDL / 同步（与原有行为一致） ============ -->
    <template v-if="!isDesign">
      <el-alert v-if="warning" :title="warning" type="warning" :closable="false" show-icon style="margin-bottom: 12px" />

      <el-card v-if="spec" shadow="never">
        <template #header>
          <div class="card-head">
            <b class="mono">{{ spec.name }}</b>
            <span class="hint">{{ spec.source_table }} → {{ spec.target_table }}</span>
            <span class="hint">主键 {{ (spec.key || []).join(', ') }}</span>
          </div>
        </template>

        <div class="toolbar" style="margin-bottom: 12px">
          <el-tooltip :disabled="auth.canOperate" content="只读账号不能执行">
            <span>
              <el-button size="small" :disabled="!auth.canOperate" :loading="busy === 'validate'" @click="doValidate">校验</el-button>
              <el-button size="small" :disabled="!auth.canOperate" :loading="busy === 'ddl'" @click="showDdl">查看 DDL</el-button>
              <el-button size="small" :disabled="!auth.canOperate" :loading="busy === 'apply'" @click="applyDdl">执行 DDL</el-button>
              <el-button size="small" type="primary" :disabled="!auth.canOperate" :loading="busy === 'sync'" @click="doSync">同步</el-button>
            </span>
          </el-tooltip>
          <span class="flex-1" />
          <el-tooltip :disabled="auth.canOperate" content="只读账号不能编辑映射" placement="bottom">
            <span>
              <el-button size="small" :disabled="!auth.canOperate" @click="openEdit">编辑</el-button>
            </span>
          </el-tooltip>
        </div>

        <el-table :data="spec.fields" size="small">
          <el-table-column prop="target" label="目标字段" width="150">
            <template #default="{ row }"><span class="mono">{{ row.target }}</span></template>
          </el-table-column>
          <el-table-column label="来源" min-width="220">
            <template #default="{ row }">{{ srcText(row) }}</template>
          </el-table-column>
          <el-table-column prop="type" label="类型" width="120" />
          <el-table-column label="码值映射" width="110">
            <template #default="{ row }">
              <el-tag v-if="row.code_map" size="small" type="warning">{{ row.code_map }}</el-tag>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="转换" width="90">
            <template #default="{ row }">
              <el-tag v-if="row.cast" size="small" type="info">cast</el-tag>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column label="非空" width="70">
            <template #default="{ row }">{{ row.not_null ? '是' : '' }}</template>
          </el-table-column>
        </el-table>
      </el-card>

      <div v-else-if="!warning" class="empty-tip">
        没有映射规格（当前账号作业目录中带 fields 的配置；示例见 examples/jobs/map_outpatient_diag.yaml）。
      </div>
    </template>

    <!-- ============ 设计模式：拖拽字段映射 ============ -->
    <div v-else v-loading="designLoading" class="design-wrap">
      <el-card shadow="never" class="design-card">
        <div class="design-top">
          <div class="design-top-item">
            <label class="top-lbl">映射名称 <span class="req">*</span></label>
            <el-input v-model="dName" :disabled="editing" maxlength="64" clearable autocomplete="off"
                      placeholder="例如 map_outpatient_diag" />
            <div class="field-hint">{{ editing ? '映射名称创建后不可修改' : '中英文、数字、下划线或短横线，不含空格和斜杠' }}</div>
          </div>
          <div class="design-top-item">
            <label class="top-lbl">描述</label>
            <el-input v-model="dDesc" maxlength="200" clearable placeholder="例如 门诊诊断明细 → 标准表（可空）" />
          </div>
        </div>
      </el-card>

      <div class="designer-grid">
        <!-- 左栏：源字段 -->
        <el-card shadow="never" class="panel">
          <template #header>
            <div class="panel-head">
              <b>源字段</b>
              <span v-if="sourceColumns.length" class="hint">{{ sourceColumns.length }} 个</span>
            </div>
          </template>

          <div class="pick-row">
            <el-select v-model="sourceConnection" filterable :loading="connectionsLoading"
                       :placeholder="connectionsLoading ? '正在加载连接…' : '源连接'"
                       style="width: 100%" @change="onSourceConnectionChange">
              <el-option v-for="c in connections" :key="c.name" :label="c.name" :value="c.name">
                <div class="option-row">
                  <span class="option-name mono">{{ c.name }}</span>
                  <span v-if="c.dialect" class="option-meta">{{ c.dialect }}</span>
                </div>
              </el-option>
            </el-select>
            <el-select v-model="sourceTable" filterable allow-create default-first-option clearable
                       :loading="sourceTablesLoading" :disabled="!sourceConnection"
                       placeholder="源表（可选可输）" style="width: 100%" @change="onSourceTableChange">
              <el-option v-for="t in sourceTables" :key="tableValue(t)" :label="tableValue(t)" :value="tableValue(t)">
                <div class="option-row">
                  <span class="option-name mono">{{ tableValue(t) }}</span>
                  <span v-if="t.kind" class="option-meta">{{ tableKindLabel(t.kind) }}</span>
                </div>
              </el-option>
            </el-select>
          </div>

          <div v-if="connectionsError" class="inline-error">
            <el-alert :title="'连接列表加载失败：' + connectionsError" type="error" :closable="false" show-icon />
            <el-button size="small" :loading="connectionsLoading" @click="loadConnections">重试</el-button>
          </div>
          <el-alert v-if="sourceTablesError" class="form-alert" type="warning" :closable="false" show-icon
                    :title="'源表清单加载失败：' + sourceTablesError + '；可直接输入表名'" />
          <el-alert v-if="sourceColumnsError" class="form-alert" type="warning" :closable="false" show-icon
                    :title="'源表字段加载失败：' + sourceColumnsError" />

          <div v-if="sourceColumnsLoading" class="list-tip">正在加载源字段…</div>
          <div v-else-if="!sourceConnection || !sourceTable" class="list-tip">先选源连接和源表</div>
          <div v-else-if="!sourceColumns.length" class="list-tip">这张表没有读到字段</div>
          <template v-else>
            <div class="select-tip">
              <template v-if="selectedSource">已选中 <code>{{ selectedSource }}</code>：点击右侧目标行的虚线框分配，再点一次取消</template>
              <template v-else>拖到右侧目标行；或点击字段选中，再点目标行</template>
            </div>
            <div class="field-list src-list">
              <div v-for="c in sourceColumns" :key="c.name" class="src-row"
                   :class="{ selected: selectedSource === c.name, dragging: draggingSource === c.name }"
                   draggable="true" :title="c.type ? c.name + ' · ' + c.type : c.name"
                   @dragstart="onSrcDragStart(c, $event)" @dragend="onSrcDragEnd"
                   @click="toggleSourceSelect(c.name)">
                <span class="mono src-name">{{ c.name }}</span>
                <span class="src-type">{{ c.type || '' }}</span>
              </div>
            </div>
          </template>
        </el-card>

        <!-- 右栏：目标字段 -->
        <el-card shadow="never" class="panel">
          <template #header>
            <div class="panel-head">
              <b>目标字段</b>
              <span v-if="targetRows.length" class="hint">{{ targetRows.length }} 个 · 已配置 {{ configuredCount }}</span>
            </div>
          </template>

          <div class="mode-tabs" role="tablist" aria-label="目标字段来源">
            <button type="button" class="mode-tab" :class="{ active: targetMode === 'std' }"
                    role="tab" :aria-selected="targetMode === 'std'" @click="switchTargetMode('std')">标准表</button>
            <button type="button" class="mode-tab" :class="{ active: targetMode === 'db' }"
                    role="tab" :aria-selected="targetMode === 'db'" @click="switchTargetMode('db')">数据库表</button>
            <span class="flex-1" />
            <el-button size="small" :loading="autoMatching" :disabled="autoMatchDisabled"
                       :title="autoMatchTitle" @click="autoMatch">自动匹配</el-button>
            <el-tooltip :disabled="auth.canOperate" content="只读账号不能导入规则表" placement="top">
              <span>
                <el-button size="small" :loading="importingStd" :disabled="!auth.canOperate"
                           title="导入规则表：.docx / .xlsx / .csv / .txt（会打开系统文件框，默认定位到桌面）"
                           @click="pickRuleFile">导入规则表</el-button>
              </span>
            </el-tooltip>
            <el-button v-if="ruleFiles.length" size="small" text title="已导入的规则表文件（可删除）"
                       @click="ruleFilesVisible = true">已导入 {{ ruleFiles.length }} 个文件</el-button>
            <input ref="fileInputRef" type="file" accept=".docx,.xlsx,.csv,.txt" style="display: none"
                   @change="onRuleFilePicked" />
          </div>

          <div class="pick-row">
            <el-select v-model="targetConnection" filterable :loading="connectionsLoading"
                       :placeholder="connectionsLoading ? '正在加载连接…' : '目标连接'"
                       style="width: 100%" @change="onTargetConnectionChange">
              <el-option v-for="c in connections" :key="c.name" :label="c.name" :value="c.name">
                <div class="option-row">
                  <span class="option-name mono">{{ c.name }}</span>
                  <span v-if="c.dialect" class="option-meta">{{ c.dialect }}</span>
                </div>
              </el-option>
            </el-select>

            <el-select v-if="targetMode === 'std'" v-model="stdTable" filterable clearable
                       :loading="stdLoading" :filter-method="onStdFilter"
                       :placeholder="stdPlaceholder" style="width: 100%"
                       @change="onStdTableChange" @visible-change="onStdVisibleChange">
              <el-option v-for="t in stdFiltered" :key="t.table" :label="t.table" :value="t.table">
                <div class="option-row">
                  <span class="option-name mono">{{ t.table }}</span>
                  <span class="option-meta">{{ t.title }}{{ t.field_count ? '（' + t.field_count + ' 字段）' : '' }}</span>
                </div>
              </el-option>
            </el-select>

            <el-select v-else v-model="targetTable" filterable allow-create default-first-option clearable
                       :loading="targetTablesLoading" :disabled="!targetConnection"
                       placeholder="目标表（可选可输）" style="width: 100%" @change="onTargetTableChange">
              <el-option v-for="t in targetTables" :key="tableValue(t)" :label="tableValue(t)" :value="tableValue(t)">
                <div class="option-row">
                  <span class="option-name mono">{{ tableValue(t) }}</span>
                  <span v-if="t.kind" class="option-meta">{{ tableKindLabel(t.kind) }}</span>
                </div>
              </el-option>
            </el-select>
          </div>

          <el-alert v-if="stdError" class="form-alert" type="warning" :closable="false" show-icon
                    :title="'标准表清单加载失败：' + stdError">
            <el-button size="small" :loading="stdLoading" @click="loadStdTables">重试</el-button>
          </el-alert>
          <el-alert v-if="showStdEmptyHint" class="form-alert" type="info" :closable="false" show-icon
                    :title="STD_IMPORT_HINT" />
          <el-alert v-if="targetTablesError" class="form-alert" type="warning" :closable="false" show-icon
                    :title="'目标表清单加载失败：' + targetTablesError + '；可直接输入表名'" />

          <div v-if="targetRowsLoading" class="list-tip">正在加载目标字段…</div>
          <template v-else>
            <el-alert v-if="targetRowsError" class="form-alert" type="warning" :closable="false" show-icon
                      :title="'目标字段加载失败：' + targetRowsError + (targetRows.length ? '（已按现有映射规格回填）' : '')" />
            <div v-if="!targetRows.length && !targetPicked" class="list-tip">
              {{ targetMode === 'std' ? '先选标准表（或切到「数据库表」）' : (targetConnection ? '先选目标表' : '先选目标连接和目标表') }}
            </div>
            <div v-else-if="!targetRows.length" class="list-tip">这张表没有读到字段</div>
            <div v-else class="field-list tgt-list">
              <div v-for="row in targetRows" :key="row.code" class="tgt-row"
                   :class="{ 'drag-over': dragOverCode === row.code, mapped: isRowMapped(row) }"
                   @dragover.prevent="onRowDragOver(row)" @drop.prevent="onDrop(row, $event)">
                <div class="tgt-title">
                  <span class="mono tgt-code">{{ row.code }}</span>
                  <span v-if="row.name" class="tgt-name">{{ row.name }}</span>
                  <el-tag v-if="row.pk" size="small" type="danger" effect="plain" disable-transitions>主键</el-tag>
                  <el-tag v-if="row.required" size="small" type="warning" effect="plain" disable-transitions>必填</el-tag>
                  <span v-if="row.note" class="tgt-note" :title="row.note">{{ row.note }}</span>
                </div>

                <div class="tgt-drop" :class="{ armed: !!selectedSource }" @click="onTargetZoneClick(row)"
                     :title="selectedSource ? '点击分配：' + selectedSource : '把左侧源字段拖到这里（或先点左侧源字段再点这里）'">
                  <template v-if="row.kind === 'source'">
                    <span v-if="row.source" class="chip-wrap" @click.stop>
                      <el-tag :type="isStaleSource(row.source) ? 'danger' : 'success'" size="small" closable
                              disable-transitions @close="clearRowSource(row)">{{ row.source }}</el-tag>
                    </span>
                    <span v-else class="drop-placeholder">{{ selectedSource ? '点击分配 ' + selectedSource : '拖入源字段 / 点击分配' }}</span>
                    <span v-if="row.source && row.autoScore" class="auto-hint"
                          :title="'自动匹配得分 ' + row.autoScore + '：' + (row.autoReason || '按名称相似度')">自动 {{ Math.round(row.autoScore * 100) }}%</span>
                    <span v-if="row.source && isStaleSource(row.source)" class="stale-hint">当前源表中没有该字段</span>
                  </template>

                  <template v-else-if="row.kind === 'const'">
                    <el-input v-model="row.const" size="small" placeholder="常量值（必填，不能为空）"
                              style="max-width: 240px" @click.stop />
                  </template>

                  <template v-else>
                    <el-select v-model="row.concat" size="small" multiple filterable :reserve-keyword="false"
                               collapse-tags collapse-tags-tooltip :max-collapse-tags="3"
                               placeholder="选择参与拼接的源字段" style="min-width: 200px; max-width: 320px" @click.stop>
                      <el-option v-for="c in sourceColumns" :key="c.name" :label="c.name" :value="c.name" />
                    </el-select>
                    <el-input v-model="row.sep" size="small" placeholder="分隔符（可空）" style="width: 120px" @click.stop />
                    <span v-if="row.concat.some(isStaleSource)" class="stale-hint">含当前源表里没有的字段</span>
                  </template>
                </div>

                <div class="tgt-opts">
                  <el-select v-model="row.kind" size="small" style="width: 96px" @change="onRowKindChange(row)">
                    <el-option label="源字段" value="source" />
                    <el-option label="常量" value="const" />
                    <el-option label="拼接" value="concat" />
                  </el-select>
                  <el-select v-model="row.map_type" size="small" style="width: 136px">
                    <el-option v-for="t in TYPE_OPTIONS" :key="t" :label="t" :value="t" />
                  </el-select>
                  <el-input v-model="row.code_map" size="small" placeholder="码值映射，如 GENDER" style="width: 150px" />
                  <el-checkbox v-model="row.not_null" size="small">非空</el-checkbox>
                  <el-checkbox v-model="row.cast" size="small">cast</el-checkbox>
                  <el-checkbox v-model="row.pk" size="small">主键</el-checkbox>
                </div>
              </div>
            </div>
          </template>
        </el-card>
      </div>

      <el-card shadow="never" class="design-foot">
        <div class="foot-row">
          <div class="foot-item">
            <span class="foot-lbl">分片列 <span class="req">*</span></span>
            <el-select v-model="shardColumn" filterable allow-create default-first-option clearable style="width: 220px"
                       :loading="sourceColumnsLoading" :disabled="!sourceTable"
                       placeholder="整数列，例如 row_id">
              <el-option v-for="c in sourceColumns" :key="c.name" :label="c.name" :value="c.name"
                         :disabled="!isIntColumn(c)">
                <div class="option-row">
                  <span class="option-name mono">{{ c.name }}</span>
                  <span v-if="c.type" class="option-meta">{{ c.type }}</span>
                  <span v-if="!isIntColumn(c)" class="option-meta">非整数</span>
                </div>
              </el-option>
            </el-select>
          </div>
          <div class="foot-item">
            <span class="foot-lbl">分片大小</span>
            <el-input-number v-model="shardSize" :min="1" :max="10000000" :step="1000" :precision="0"
                             controls-position="right" style="width: 150px" />
          </div>
          <span class="foot-summary">
            已映射 <b>{{ configuredCount }}</b> 个字段
            <template v-if="keyCodes.length"> · 主键 <code class="mono">{{ keyCodes.join(', ') }}</code></template>
            <template v-else> · <span class="warn">还没勾选主键</span></template>
            <template v-if="keyUnmapped.length"> · <span class="warn">主键未映射：{{ keyUnmapped.join('、') }}</span></template>
          </span>
          <span class="flex-1" />
          <el-tooltip :disabled="auth.canOperate" content="只读账号不能保存映射" placement="top">
            <span class="head-action">
              <el-button type="primary" :loading="saving" :disabled="!auth.canOperate" @click="saveMapping">保存映射</el-button>
            </span>
          </el-tooltip>
        </div>
      </el-card>
    </div>

    <el-dialog v-model="checksVisible" :title="`映射校验：${job}`" width="640px">
      <el-table :data="checks" size="small" max-height="380">
        <el-table-column prop="level" label="级别" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.level === 'FAIL' ? 'danger' : row.level === 'WARN' ? 'warning' : 'success'">{{ row.level }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="code" label="代码" width="80" />
        <el-table-column prop="message" label="说明" />
      </el-table>
      <template #footer><el-button @click="checksVisible = false">关闭</el-button></template>
    </el-dialog>

    <el-dialog v-model="ruleFilesVisible" title="已导入的规则表文件" width="760px">
      <div class="rules-hint">
        每次导入都会归一化成一份统一格式 CSV 存到规则表文件夹：
        <code class="mono">{{ ruleFilesDir || 'SYNCGUARD_HOME/users/<账号>/rule_tables' }}</code>
        （可直接用 Excel 打开、也能重新导入）。删掉文件后，它带来的标准表会一起从下拉里消失。
      </div>
      <el-table v-if="ruleFiles.length" :data="ruleFiles" size="small" max-height="360">
        <el-table-column label="文件" min-width="230">
          <template #default="{ row }"><span class="mono">{{ row.file }}</span></template>
        </el-table-column>
        <el-table-column label="原始文件" min-width="200">
          <template #default="{ row }">{{ row.original || '—' }}</template>
        </el-table-column>
        <el-table-column label="表 / 字段" width="100">
          <template #default="{ row }">{{ row.tables }} / {{ row.fields }}</template>
        </el-table-column>
        <el-table-column label="导入时间" width="150">
          <template #default="{ row }">{{ row.modified_at }}</template>
        </el-table-column>
        <el-table-column label="操作" width="76">
          <template #default="{ row }">
            <el-button size="small" type="danger" text :loading="deletingFile === row.file"
                       :disabled="!auth.canOperate" @click="deleteRuleFile(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-else class="list-tip">还没有导入过规则表文件。</div>
      <template #footer><el-button @click="ruleFilesVisible = false">关闭</el-button></template>
    </el-dialog>

    <el-dialog v-model="ddlVisible" :title="`DDL：${spec?.target_table || ''}`" width="780px">
      <pre class="ddl">{{ ddlText }}</pre>
      <template #footer><el-button @click="ddlVisible = false">关闭</el-button></template>
    </el-dialog>
  </div>
</template>


<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import { api } from '@/api'
import { useAuth } from '@/stores/auth'

interface ConnectionItem { name: string; dialect?: string }
interface TableItem { schema?: string; name: string; kind?: string; display: string }
interface ColumnItem { name: string; type?: string; nullable?: boolean | string }
interface StdTableItem { table: string; title?: string; source?: string; kind?: string; pk?: string[]; field_count?: number; required_count?: number }
interface StdFieldItem { code: string; name?: string; raw_type?: string; raw_len?: string; pg_type?: string; map_type?: string; required?: boolean; pk?: boolean; note?: string; values?: string }
interface ColumnsResponse { table?: string; columns?: unknown; primary_key?: unknown; unique_keys?: unknown }
type FieldKind = 'source' | 'const' | 'concat'
type TargetMode = 'std' | 'db'

interface TargetRow {
  code: string
  name: string
  note: string
  required: boolean
  pk: boolean
  // 当前选择的映射类型（标准表 = map_type，数据库表 = 由列类型推断，默认 text）
  map_type: string
  kind: FieldKind
  source: string
  const: string
  concat: string[]
  sep: string
  code_map: string
  cast: boolean
  not_null: boolean
  // 自动匹配留下的提示（不提交，仅展示）
  autoScore: number
  autoReason: string
}

interface MappingPayload {
  name: string
  description: string
  source: { connection: string; table: string }
  target: { connection: string; table: string }
  key: string[]
  shard: { column: string; size: number }
  fields: Record<string, any>[]
}

const TYPE_OPTIONS = ['text', 'integer', 'bigint', 'numeric(12,2)', 'numeric(18,4)', 'date', 'timestamp', 'boolean']
const NAME_RE = /^[A-Za-z0-9_\u3400-\u9fff-]+$/
const AUTO_MATCH_MIN_SCORE = 0.7
const DEFAULT_SHARD_SIZE = 5000
const STD_IMPORT_HINT = '还没有标准表：点「导入规则表」选文件（.docx / .xlsx / .csv / .txt，系统文件框默认打开桌面），'
  + '或在命令行跑 python -m syncguard spec --do import --file <规则表>'

const auth = useAuth()

// ---------- 查看模式（原有状态） ----------
const jobs = ref<any[]>([])
const job = ref('')
const spec = ref<any>(null)
const loading = ref(false)
const warning = ref('')
const busy = ref('')

const checksVisible = ref(false)
const checks = ref<any[]>([])
const ddlVisible = ref(false)
const ddlText = ref('')

// ---------- 模式：view = 详情，design = 拖拽设计器 ----------
const mode = ref<'view' | 'design'>('view')
const isDesign = computed(() => mode.value === 'design')

// ---------- 设计器状态 ----------
const editing = ref(false)
const dName = ref('')
const dDesc = ref('')

const connections = ref<ConnectionItem[]>([])
const connectionsLoading = ref(false)
const connectionsError = ref('')

const sourceConnection = ref('')
const sourceTables = ref<TableItem[]>([])
const sourceTablesLoading = ref(false)
const sourceTablesError = ref('')
const sourceTable = ref('')
const sourceColumns = ref<ColumnItem[]>([])
const sourceColumnsLoading = ref(false)
const sourceColumnsError = ref('')
const selectedSource = ref('')
const draggingSource = ref('')
const dragOverCode = ref('')

const targetMode = ref<TargetMode>('std')
const stdItems = ref<StdTableItem[]>([])
const stdLoaded = ref(false)
const stdLoading = ref(false)
const stdError = ref('')
const stdKeyword = ref('')
const stdTable = ref('')
const stdFieldsLoading = ref(false)
const stdFieldsError = ref('')

const targetConnection = ref('')
const targetTables = ref<TableItem[]>([])
const targetTablesLoading = ref(false)
const targetTablesError = ref('')
const targetTable = ref('')
const targetColumnsLoading = ref(false)
const targetColumnsError = ref('')

const targetRows = ref<TargetRow[]>([])

const shardColumn = ref('')
const shardSize = ref(DEFAULT_SHARD_SIZE)
const INT_TYPE_RE = /smallint|integer|bigint|int2|int4|int8|serial/i
function isIntColumn(c: { type?: string }): boolean {
  return INT_TYPE_RE.test(String(c.type || ''))
}
const autoMatching = ref(false)
const importingStd = ref(false)
const fileInputRef = ref<HTMLInputElement | null>(null)
const ruleFiles = ref<any[]>([])
const ruleFilesDir = ref('')
const ruleFilesVisible = ref(false)
const deletingFile = ref('')
const saving = ref(false)
const designLoading = ref(false)

// 进入设计器时的状态快照：返回时用来判断有没有未保存的修改
let designSnapshot = ''
let designSnapshotHadWork = false

// 防竞态：每类异步加载各一个自增令牌，返回时令牌不一致就丢弃结果
let connReq = 0
let srcTablesReq = 0
let srcColsReq = 0
let stdListReq = 0
let stdDetailReq = 0
let tgtTablesReq = 0
let tgtColsReq = 0
let designInitReq = 0

// ---------- 计算属性 ----------
const stdFiltered = computed<StdTableItem[]>(() => {
  const kw = stdKeyword.value
  if (!kw) return stdItems.value
  return stdItems.value.filter((t) => `${t.table} ${t.title || ''} ${t.source || ''}`.toLowerCase().includes(kw))
})

const targetRowsLoading = computed(() => stdFieldsLoading.value || targetColumnsLoading.value)
const targetRowsError = computed(() => (targetMode.value === 'std' ? stdFieldsError.value : targetColumnsError.value))
const targetPicked = computed(() => (targetMode.value === 'std' ? !!stdTable.value : !!targetTable.value))
const stdPlaceholder = computed(() => {
  if (stdLoading.value) return '正在加载标准表…'
  return stdItems.value.length ? '选择标准表' : '没有可用的标准表'
})
const showStdEmptyHint = computed(() => (
  stdLoaded.value && !stdLoading.value && !stdError.value && !stdItems.value.length &&
  (targetMode.value === 'std' || !targetTable.value)
))
const configuredCount = computed(() => targetRows.value.filter((r) => isRowMapped(r)).length)
const keyCodes = computed(() => targetRows.value.filter((r) => r.pk).map((r) => r.code))
const keyUnmapped = computed(() => {
  const mapped = new Set(targetRows.value.filter((r) => isRowMapped(r)).map((r) => r.code))
  return keyCodes.value.filter((c) => !mapped.has(c))
})
const sourceColumnSet = computed(() => new Set(sourceColumns.value.map((c) => c.name)))
const autoMatchDisabled = computed(() => (
  !auth.canOperate || autoMatching.value || !sourceColumns.value.length || !targetRows.value.length
))
const autoMatchTitle = computed(() => {
  if (!auth.canOperate) return '只读账号不能自动匹配'
  if (!sourceColumns.value.length) return '先选源表并加载源字段'
  if (!targetRows.value.length) return '先选目标表并加载目标字段'
  return '按字段名 / 中文名相似度给目标字段挑源字段（只填还没分配的行，分数阈值 0.6）'
})

// ---------- 小工具 ----------
function tableValue(table: TableItem | string | null | undefined): string {
  if (typeof table === 'string') return table.trim()
  const display = String(table?.display || '').trim()
  if (display) return display
  const schema = String(table?.schema || '').trim()
  const name = String(table?.name || '').trim()
  return schema && name ? `${schema}.${name}` : name
}

function tableKindLabel(kind?: string | null): string {
  const raw = String(kind || '').trim()
  if (!raw) return ''
  switch (raw.toLowerCase()) {
    case 'table':
    case 'base table':
    case 'r':
      return '表'
    case 'view':
    case 'v':
      return '视图'
    case 'partitioned':
    case 'p':
      return '分区表'
    case 'matview':
    case 'm':
      return '物化视图'
    default:
      return raw
  }
}

function normalizeTables(items: unknown): TableItem[] {
  const list: any[] = Array.isArray(items) ? items : []
  const out: TableItem[] = []
  const seen = new Set<string>()
  for (const raw of list) {
    const item: TableItem = typeof raw === 'string'
      ? { name: raw, display: raw }
      : { schema: raw?.schema, name: raw?.name, kind: raw?.kind, display: raw?.display }
    const value = tableValue(item)
    if (!value || seen.has(value)) continue
    seen.add(value)
    item.display = value
    if (!item.name) item.name = value
    out.push(item)
  }
  return out
}

function normalizeColumns(items: unknown): ColumnItem[] {
  const list: any[] = Array.isArray(items) ? items : []
  const out: ColumnItem[] = []
  const seen = new Set<string>()
  for (const raw of list) {
    const name = String(raw?.name ?? (typeof raw === 'string' ? raw : '')).trim()
    if (!name || seen.has(name)) continue
    seen.add(name)
    out.push({ name, type: raw?.type ? String(raw.type) : undefined, nullable: raw?.nullable })
  }
  return out
}

function allowedType(value?: string | null): string {
  const v = String(value || '').trim()
  return TYPE_OPTIONS.includes(v) ? v : 'text'
}

// 数据库表没有 map_type：按列类型粗略推一个，认不出来就用 text（用户可改）
function inferMapType(rawType?: string | null): string {
  const t = String(rawType || '').toLowerCase()
  if (!t) return 'text'
  if (t.includes('bool')) return 'boolean'
  if (t.includes('timestamp')) return 'timestamp'
  if (t === 'date') return 'date'
  if (t.includes('bigint') || t.includes('int8')) return 'bigint'
  if (t.includes('int') || t.includes('serial')) return 'integer'
  if (t.includes('numeric') || t.includes('decimal')) return 'numeric(12,2)'
  return 'text'
}

function previewNames(list: string[], limit = 3): string {
  const uniq = Array.from(new Set(list.map((x) => String(x))))
  return uniq.length <= limit ? uniq.join('、') : uniq.slice(0, limit).join('、') + ' 等 ' + uniq.length + ' 个'
}

// ---------- 目标行模型 ----------
function makeRow(init: Partial<TargetRow> & { code: string }): TargetRow {
  return {
    code: init.code,
    name: init.name || '',
    note: init.note || '',
    required: !!init.required,
    pk: !!init.pk,
    map_type: allowedType(init.map_type),
    kind: 'source',
    source: '',
    const: '',
    concat: [],
    sep: '',
    code_map: '',
    cast: false,
    not_null: false,
    autoScore: 0,
    autoReason: ''
  }
}

function rowsFromStd(fields: StdFieldItem[]): TargetRow[] {
  const out: TargetRow[] = []
  const seen = new Set<string>()
  for (const f of fields) {
    const code = String(f?.code || '').trim()
    if (!code || seen.has(code)) continue
    seen.add(code)
    const note = [String(f.pg_type || '').trim(), String(f.note || '').trim()].filter(Boolean).join(' · ')
    out.push(makeRow({
      code,
      name: String(f.name || ''),
      note,
      required: !!f.required,
      pk: !!f.pk,
      map_type: f.map_type || 'text'
    }))
  }
  return out
}

function rowsFromDb(columns: ColumnItem[], primaryKey: string[]): TargetRow[] {
  const pkSet = new Set((primaryKey || []).map((x) => String(x)))
  return columns.map((c) => makeRow({
    code: c.name,
    name: '',
    note: c.type || '',
    required: false,
    pk: pkSet.has(c.name),
    map_type: inferMapType(c.type)
  }))
}

function applySpecField(row: TargetRow, f: any) {
  const kind: FieldKind = f?.kind === 'const' ? 'const' : f?.kind === 'concat' ? 'concat' : 'source'
  row.kind = kind
  row.map_type = allowedType(f?.type || row.map_type)
  row.source = kind === 'source' ? String(f?.source || '') : ''
  row.const = kind === 'const' ? (f?.const === null || f?.const === undefined ? '' : String(f.const)) : ''
  row.concat = kind === 'concat' && Array.isArray(f?.concat) ? f.concat.map((x: any) => String(x)) : []
  row.sep = kind === 'concat' ? String(f?.sep || '') : ''
  row.code_map = String(f?.code_map || '')
  row.cast = !!f?.cast
  row.not_null = !!f?.not_null
  row.autoScore = 0
  row.autoReason = ''
}

function mergeSpecFields(baseRows: TargetRow[], specFields: any[], key: string[]): TargetRow[] {
  const out: TargetRow[] = baseRows.slice()
  const byCode = new Map<string, TargetRow>()
  for (const r of out) byCode.set(r.code, r)
  for (const f of specFields) {
    const code = String(f?.target || '').trim()
    if (!code) continue
    let row = byCode.get(code)
    if (!row) {
      row = makeRow({
        code,
        name: '',
        note: '来自现有映射规格（当前目标表里没找到同名字段）',
        map_type: f?.type || 'text'
      })
      byCode.set(code, row)
      out.push(row)
    }
    applySpecField(row, f)
  }
  const keySet = new Set((key || []).map((x) => String(x)))
  for (const r of out) r.pk = keySet.has(r.code)
  return out
}

// ---------- 行状态判断 ----------
function isRowMapped(row: TargetRow): boolean {
  if (row.kind === 'source') return !!String(row.source || '').trim()
  if (row.kind === 'const') return String(row.const ?? '').trim() !== ''
  if (row.kind === 'concat') return Array.isArray(row.concat) && row.concat.length > 0
  return false
}

function hasConfiguredRows(): boolean {
  return targetRows.value.some((r) => isRowMapped(r))
}

function isStaleSource(name: string): boolean {
  const s = String(name || '').trim()
  if (!s || !sourceColumns.value.length) return false
  return !sourceColumnSet.value.has(s)
}

function designSignature(): string {
  const rows = targetRows.value.map((r) => [
    r.code, r.kind, r.source, r.const, r.concat, r.sep, r.map_type,
    r.code_map, r.cast ? 1 : 0, r.not_null ? 1 : 0, r.pk ? 1 : 0
  ])
  return JSON.stringify([
    dName.value, dDesc.value, sourceConnection.value, sourceTable.value, targetMode.value,
    stdTable.value, targetConnection.value, targetTable.value, shardColumn.value, shardSize.value, rows
  ])
}

function captureDesignSnapshot() {
  designSnapshot = designSignature()
  designSnapshotHadWork = hasConfiguredRows()
}

// 只改了连接/表、一个字段都没配时不算“有未保存的修改”，免得误弹确认
function designDirty(): boolean {
  if (designSnapshot === '' || designSignature() === designSnapshot) return false
  return designSnapshotHadWork || hasConfiguredRows()
}

// ---------- 清空 / 重置 ----------
function clearSourceColumns() {
  srcColsReq++
  sourceColumnsLoading.value = false
  sourceColumnsError.value = ''
  sourceColumns.value = []
  selectedSource.value = ''
  draggingSource.value = ''
  dragOverCode.value = ''
}

function clearTargetRows() {
  stdDetailReq++
  tgtColsReq++
  stdFieldsLoading.value = false
  targetColumnsLoading.value = false
  stdFieldsError.value = ''
  targetColumnsError.value = ''
  targetRows.value = []
}

function resetDesigner() {
  designInitReq++
  connReq++
  srcTablesReq++
  srcColsReq++
  stdListReq++
  stdDetailReq++
  tgtTablesReq++
  tgtColsReq++
  editing.value = false
  dName.value = ''
  dDesc.value = ''
  connections.value = []
  connectionsLoading.value = false
  connectionsError.value = ''
  sourceConnection.value = ''
  sourceTables.value = []
  sourceTablesLoading.value = false
  sourceTablesError.value = ''
  sourceTable.value = ''
  sourceColumns.value = []
  sourceColumnsLoading.value = false
  sourceColumnsError.value = ''
  selectedSource.value = ''
  draggingSource.value = ''
  dragOverCode.value = ''
  targetMode.value = 'std'
  stdItems.value = []
  stdLoaded.value = false
  stdLoading.value = false
  stdError.value = ''
  stdKeyword.value = ''
  stdTable.value = ''
  stdFieldsLoading.value = false
  stdFieldsError.value = ''
  targetConnection.value = ''
  targetTables.value = []
  targetTablesLoading.value = false
  targetTablesError.value = ''
  targetTable.value = ''
  targetColumnsLoading.value = false
  targetColumnsError.value = ''
  targetRows.value = []
  shardColumn.value = ''
  shardSize.value = DEFAULT_SHARD_SIZE
  autoMatching.value = false
  saving.value = false
  designLoading.value = false
  designSnapshot = ''
  designSnapshotHadWork = false
}

// ---------- 设计器：加载数据（全部带令牌防竞态） ----------
async function loadConnections() {
  const token = ++connReq
  connectionsLoading.value = true
  connectionsError.value = ''
  try {
    const r = await api<{ items?: ConnectionItem[] }>('/connections')
    if (token !== connReq) return
    connections.value = Array.isArray(r?.items) ? r.items.filter((c: any) => !!c?.name) : []
  } catch (e: any) {
    if (token !== connReq) return
    connections.value = []
    connectionsError.value = e?.message || '连接列表加载失败'
  } finally {
    if (token === connReq) connectionsLoading.value = false
  }
}

async function loadStdTables() {
  const token = ++stdListReq
  stdLoading.value = true
  stdError.value = ''
  try {
    const r = await api<any>('/std-tables')
    if (token !== stdListReq) return
    const items: any[] = Array.isArray(r?.items) ? r.items : []
    stdItems.value = items
      .filter((t: any) => t && t.table)
      .map((t: any) => ({
        table: String(t.table),
        title: String(t.title || ''),
        source: String(t.source || ''),
        kind: String(t.kind || ''),
        pk: Array.isArray(t.pk) ? t.pk.map(String) : [],
        field_count: Number(t.field_count) || 0,
        required_count: Number(t.required_count) || 0
      }))
    ruleFiles.value = Array.isArray(r?.files) ? r.files : []
    ruleFilesDir.value = String(r?.dir || '')
    stdLoaded.value = true
  } catch (e: any) {
    if (token !== stdListReq) return
    stdItems.value = []
    stdError.value = e?.message || '标准表清单加载失败'
  } finally {
    if (token === stdListReq) stdLoading.value = false
  }
}

// ---------- 导入规则表（系统文件框：优先 showOpenFilePicker 并 startIn: 'desktop'，不支持时退回 <input type=file>） ----------
async function pickRuleFile() {
  if (!auth.canOperate || importingStd.value) return
  const w = window as any
  if (typeof w.showOpenFilePicker === 'function') {
    try {
      const handles = await w.showOpenFilePicker({ startIn: 'desktop', multiple: false })
      const f = await handles[0].getFile()
      await importRuleFile(f)
      return
    } catch (e: any) {
      if (e?.name === 'AbortError') return     // 用户取消
      // 其它错误（不支持 startIn 等）→ 落到 <input type="file">
    }
  }
  fileInputRef.value?.click()
}

function onRuleFilePicked(e: Event) {
  const input = e.target as HTMLInputElement
  const f = input.files?.[0]
  input.value = ''
  if (f) void importRuleFile(f)
}

async function importRuleFile(f: File) {
  if (importingStd.value) return
  importingStd.value = true
  try {
    const fd = new FormData()
    fd.append('file', f, f.name)
    const r = await api<any>('/std-tables/import', { method: 'POST', body: fd })
    const imported: any[] = Array.isArray(r?.imported) ? r.imported : []
    await loadStdTables()
    const first = imported[0]?.table
    if (first) {
      targetMode.value = 'std'          // 空标准表时设计器会自动切到「数据库表」，导入后切回来
      stdTable.value = String(first)
      stdKeyword.value = ''
      void loadStdFields(String(first))
    }
    const n = imported.reduce((s, x) => s + (Number(x.field_count) || 0), 0)
    const names = imported.map((x) => x.table).slice(0, 3).join('、')
    const saved = r?.rule_file ? `；已存为 rule_tables/${r.rule_file}` : ''
    ElMessage.success(`已导入 ${imported.length} 张规则表（${n} 个字段）：${names}${imported.length > 3 ? ' 等' : ''}${saved}`)
  } catch (e: any) {
    ElMessage.error(e?.message || '导入规则表失败')
  } finally {
    importingStd.value = false
  }
}

async function deleteRuleFile(row: any) {
  const name = String(row?.file || '')
  if (!name || !auth.canOperate || deletingFile.value) return
  try {
    await ElMessageBox.confirm(
      `删除规则表文件「${name}」？文件夹里的这份 CSV 会被删掉，它带来的 ${row?.tables ?? 0} 张标准表也会一起从下拉里消失。`,
      '删除规则表文件',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  deletingFile.value = name
  try {
    await api(`/std-tables/files/${encodeURIComponent(name)}`, { method: 'DELETE' })
    ElMessage.success(`已删除规则表文件：${name}`)
    await loadStdTables()
    if (stdTable.value && !stdItems.value.some((t: any) => t.table === stdTable.value)) {
      stdTable.value = ''
      targetRows.value = []
    }
    if (!ruleFiles.value.length) ruleFilesVisible.value = false
  } catch (e: any) {
    ElMessage.error(e?.message || '删除规则表文件失败')
  } finally {
    deletingFile.value = ''
  }
}

async function loadSourceTables(connection: string) {
  const token = ++srcTablesReq
  sourceTablesLoading.value = true
  sourceTablesError.value = ''
  sourceTables.value = []
  try {
    const r = await api<{ items?: unknown }>(`/connections/${encodeURIComponent(connection)}/tables`)
    if (token !== srcTablesReq) return
    sourceTables.value = normalizeTables(r?.items)
  } catch (e: any) {
    if (token !== srcTablesReq) return
    sourceTablesError.value = e?.message || '源表清单加载失败'
  } finally {
    if (token === srcTablesReq) sourceTablesLoading.value = false
  }
}

async function loadSourceColumns(connection: string, table: string, useDefaultShard = false) {
  const token = ++srcColsReq
  sourceColumnsLoading.value = true
  sourceColumnsError.value = ''
  sourceColumns.value = []
  selectedSource.value = ''
  try {
    const r = await api<ColumnsResponse>(
      `/connections/${encodeURIComponent(connection)}/columns?table=${encodeURIComponent(table)}`
    )
    if (token !== srcColsReq) return
    const cols = normalizeColumns(r?.columns)
    sourceColumns.value = cols
    if (useDefaultShard) {
      shardColumn.value = cols.some((c) => c.name === 'row_id') ? 'row_id' : ''
    }
  } catch (e: any) {
    if (token !== srcColsReq) return
    sourceColumns.value = []
    sourceColumnsError.value = e?.message || '源表字段加载失败'
  } finally {
    if (token === srcColsReq) sourceColumnsLoading.value = false
  }
}

async function loadStdFields(table: string) {
  const token = ++stdDetailReq
  stdFieldsLoading.value = true
  stdFieldsError.value = ''
  targetRows.value = []
  try {
    const r = await api<any>(`/std-tables/${encodeURIComponent(table)}`)
    if (token !== stdDetailReq) return
    const fields: StdFieldItem[] = Array.isArray(r?.fields) ? r.fields : []
    targetRows.value = rowsFromStd(fields)
  } catch (e: any) {
    if (token !== stdDetailReq) return
    targetRows.value = []
    stdFieldsError.value = e?.message || '标准表字段加载失败'
  } finally {
    if (token === stdDetailReq) stdFieldsLoading.value = false
  }
}

async function loadTargetTables(connection: string) {
  const token = ++tgtTablesReq
  targetTablesLoading.value = true
  targetTablesError.value = ''
  targetTables.value = []
  try {
    const r = await api<{ items?: unknown }>(`/connections/${encodeURIComponent(connection)}/tables`)
    if (token !== tgtTablesReq) return
    targetTables.value = normalizeTables(r?.items)
  } catch (e: any) {
    if (token !== tgtTablesReq) return
    targetTablesError.value = e?.message || '目标表清单加载失败'
  } finally {
    if (token === tgtTablesReq) targetTablesLoading.value = false
  }
}

async function loadTargetColumns(connection: string, table: string) {
  const token = ++tgtColsReq
  targetColumnsLoading.value = true
  targetColumnsError.value = ''
  targetRows.value = []
  try {
    const r = await api<ColumnsResponse>(
      `/connections/${encodeURIComponent(connection)}/columns?table=${encodeURIComponent(table)}`
    )
    if (token !== tgtColsReq) return
    const pk = Array.isArray(r?.primary_key) ? r.primary_key.map((x: any) => String(x)) : []
    targetRows.value = rowsFromDb(normalizeColumns(r?.columns), pk)
  } catch (e: any) {
    if (token !== tgtColsReq) return
    targetRows.value = []
    targetColumnsError.value = e?.message || '目标表字段加载失败'
  } finally {
    if (token === tgtColsReq) targetColumnsLoading.value = false
  }
}

// ---------- 设计器：选择变化 ----------
function onSourceConnectionChange() {
  srcTablesReq++
  sourceTables.value = []
  sourceTablesError.value = ''
  sourceTablesLoading.value = false
  sourceTable.value = ''
  clearSourceColumns()
  const conn = String(sourceConnection.value || '').trim()
  if (conn) void loadSourceTables(conn)
}

function onSourceTableChange() {
  clearSourceColumns()
  shardColumn.value = ''
  const conn = String(sourceConnection.value || '').trim()
  const table = String(sourceTable.value || '').trim()
  if (conn && table) void loadSourceColumns(conn, table, true)
}

function onTargetConnectionChange() {
  tgtTablesReq++
  targetTables.value = []
  targetTablesError.value = ''
  targetTablesLoading.value = false
  targetTable.value = ''
  if (targetMode.value === 'db') clearTargetRows()
  const conn = String(targetConnection.value || '').trim()
  if (conn) void loadTargetTables(conn)
}

function onTargetTableChange() {
  if (targetMode.value !== 'db') return
  clearTargetRows()
  const conn = String(targetConnection.value || '').trim()
  const table = String(targetTable.value || '').trim()
  if (conn && table) void loadTargetColumns(conn, table)
}

function onStdTableChange() {
  clearTargetRows()
  const table = String(stdTable.value || '').trim()
  if (table) void loadStdFields(table)
}

function onStdFilter(query: string) {
  stdKeyword.value = String(query || '').trim().toLowerCase()
}

function onStdVisibleChange(visible: boolean) {
  if (!visible) stdKeyword.value = ''
}

async function switchTargetMode(next: TargetMode) {
  if (targetMode.value === next) return
  if (hasConfiguredRows()) {
    try {
      await ElMessageBox.confirm('切换目标来源（标准表 / 数据库表）会清空当前目标字段和已做的映射分配，确定继续？', '确认', {
        type: 'warning', confirmButtonText: '继续切换', cancelButtonText: '取消'
      })
    } catch {
      return
    }
  }
  targetMode.value = next
  clearTargetRows()
  if (next === 'std') {
    if (stdTable.value) void loadStdFields(stdTable.value)
  } else {
    if (targetConnection.value) void loadTargetTables(targetConnection.value)
    if (targetConnection.value && targetTable.value) void loadTargetColumns(targetConnection.value, targetTable.value)
  }
}

// ---------- 设计器：拖拽 / 点选分配 ----------
function toggleSourceSelect(name: string) {
  selectedSource.value = selectedSource.value === name ? '' : name
}

function onSrcDragStart(col: ColumnItem, e: DragEvent) {
  draggingSource.value = col.name
  const dt = e.dataTransfer
  if (!dt) return
  dt.effectAllowed = 'copy'
  dt.setData('text/plain', col.name)
  try {
    dt.setData('application/x-sg-source-field', col.name)
  } catch {
    // 个别环境限制自定义 MIME：text/plain 已经够用
  }
}

function onSrcDragEnd() {
  draggingSource.value = ''
  dragOverCode.value = ''
}

function onRowDragOver(row: TargetRow) {
  dragOverCode.value = row.code
}

function onDrop(row: TargetRow, e: DragEvent) {
  dragOverCode.value = ''
  const sourceName = String(e.dataTransfer?.getData('text/plain') || '').trim()
  if (!sourceName) return
  if (assignSource(row, sourceName)) selectedSource.value = ''
}

function assignSource(row: TargetRow, name: string): boolean {
  const src = String(name || '').trim()
  if (!src) return false
  if (!sourceColumnSet.value.has(src)) {
    ElMessage.warning(`源表中没有字段：${src}`)
    return false
  }
  row.kind = 'source'
  row.source = src
  row.autoScore = 0
  row.autoReason = ''
  return true
}

function onTargetZoneClick(row: TargetRow) {
  const src = selectedSource.value
  if (!src) return
  if (assignSource(row, src)) selectedSource.value = ''
}

function clearRowSource(row: TargetRow) {
  row.source = ''
  row.autoScore = 0
  row.autoReason = ''
}

function onRowKindChange(row: TargetRow) {
  if (row.kind !== 'source') {
    row.autoScore = 0
    row.autoReason = ''
  }
}

// ---------- 设计器：自动匹配 ----------
async function autoMatch() {
  if (autoMatchDisabled.value) return
  autoMatching.value = true
  try {
    const r = await api<any>('/mappings/auto-match', {
      method: 'POST',
      json: {
        source_fields: sourceColumns.value.map((c) => ({ name: c.name, type: c.type || '' })),
        target_fields: targetRows.value.map((f) => ({ code: f.code, name: f.name || '', map_type: f.map_type || 'text' }))
      }
    })
    const items: any[] = Array.isArray(r?.items) ? r.items : []
    const byCode = new Map<string, TargetRow>()
    for (const row of targetRows.value) byCode.set(row.code, row)
    let matched = 0
    for (const item of items) {
      const row = byCode.get(String(item?.target || ''))
      if (!row) continue
      // 已经分配过（或选了常量 / 拼接）的行不动
      if (row.kind !== 'source' || String(row.source || '').trim()) continue
      const top = Array.isArray(item?.candidates) ? item.candidates[0] : null
      if (!top) continue
      const score = Number(top.score)
      const sourceName = String(top.source || '').trim()
      if (!sourceName || !Number.isFinite(score) || score < AUTO_MATCH_MIN_SCORE) continue
      if (!sourceColumnSet.value.has(sourceName)) continue
      row.kind = 'source'
      row.source = sourceName
      row.autoScore = score
      row.autoReason = String(top.reason || '')
      matched++
    }
    if (matched > 0) {
      ElMessage.success(`自动匹配了 ${matched} 个字段（按名称相似度，请逐个检查）`)
    } else {
      ElMessage.info('没有可自动匹配的字段：候选分数都低于 0.6，或目标行已经分配过了')
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '自动匹配失败')
  } finally {
    autoMatching.value = false
  }
}

// ---------- 设计器：进入 / 返回 / 回填 ----------
async function openCreate() {
  if (!auth.canOperate) return
  resetDesigner()
  const init = designInitReq
  editing.value = false
  mode.value = 'design'
  await Promise.all([loadConnections(), loadStdTables()])
  if (init !== designInitReq || mode.value !== 'design') return
  // 没导入过标准表：自动切到「数据库表」
  if (stdLoaded.value && !stdItems.value.length) targetMode.value = 'db'
  captureDesignSnapshot()
}

async function openEdit() {
  const name = String(job.value || spec.value?.name || '').trim()
  if (!auth.canOperate || !name) return
  resetDesigner()
  const init = designInitReq
  editing.value = true
  dName.value = name
  mode.value = 'design'
  designLoading.value = true
  try {
    const detail = await api<any>(`/mapping?job=${encodeURIComponent(name)}`)
    if (init !== designInitReq) return
    await prefillDesigner(detail, init)
  } catch (e: any) {
    if (init !== designInitReq) return
    ElMessage.error(e?.message || '映射规格读取失败')
    mode.value = 'view'
    resetDesigner()
    return
  } finally {
    if (init === designInitReq) designLoading.value = false
  }
  if (init !== designInitReq || mode.value !== 'design') return
  captureDesignSnapshot()
}

async function prefillDesigner(detail: any, init: number) {
  dDesc.value = String(detail?.description || '')
  const srcConn = String(detail?.source_connection || '').trim()
  const srcTbl = String(detail?.source_table || '').trim()
  const dstConn = String(detail?.target_connection || '').trim()
  const dstTbl = String(detail?.target_table || '').trim()
  sourceConnection.value = srcConn
  sourceTable.value = srcTbl
  targetConnection.value = dstConn
  targetTable.value = dstTbl
  shardColumn.value = String(detail?.shard_column || '')
  const size = Number(detail?.shard_size)
  shardSize.value = Number.isFinite(size) && size > 0 ? Math.round(size) : DEFAULT_SHARD_SIZE

  await Promise.all([loadConnections(), loadStdTables()])
  if (init !== designInitReq) return

  const pending: Promise<unknown>[] = []
  if (srcConn) pending.push(loadSourceTables(srcConn))
  if (srcConn && srcTbl) pending.push(loadSourceColumns(srcConn, srcTbl, false))

  // 目标表在标准表清单里 → 标准表模式；否则走数据库表（source_table 可能不带 public. 前缀，直接用原值查）
  const inStd = stdItems.value.some((t) => t.table === dstTbl)
  if (inStd) {
    targetMode.value = 'std'
    stdTable.value = dstTbl
    pending.push(loadStdFields(dstTbl))
  } else {
    targetMode.value = 'db'
    if (dstConn) pending.push(loadTargetTables(dstConn))
    if (dstConn && dstTbl) pending.push(loadTargetColumns(dstConn, dstTbl))
  }
  await Promise.all(pending)
  if (init !== designInitReq) return

  const specFields: any[] = Array.isArray(detail?.fields) ? detail.fields : []
  const specKey: string[] = Array.isArray(detail?.key) ? detail.key.map((k: any) => String(k)) : []
  // 目标字段没加载出来（比如 /columns 404）时，用规格里的 target 列表兜底
  targetRows.value = mergeSpecFields(targetRows.value, specFields, specKey)
}

async function backToView() {
  if (saving.value) return
  if (designDirty()) {
    try {
      await ElMessageBox.confirm('有还没保存的修改，确定放弃并返回？', '确认', {
        type: 'warning', confirmButtonText: '放弃修改', cancelButtonText: '继续编辑'
      })
    } catch {
      return
    }
  }
  mode.value = 'view'
  resetDesigner()
}

// ---------- 设计器：保存 ----------
function buildPayload(): { ok: true; payload: MappingPayload } | { ok: false; message: string } {
  const name = String(dName.value || '').trim()
  if (!name) return { ok: false, message: '请填写映射名称' }
  if (!editing.value && !NAME_RE.test(name)) {
    return { ok: false, message: '映射名称只能包含中英文、数字、下划线或短横线（不含空格、点和斜杠）' }
  }
  const srcConn = String(sourceConnection.value || '').trim()
  const srcTbl = String(sourceTable.value || '').trim()
  const dstConn = String(targetConnection.value || '').trim()
  const dstTbl = targetMode.value === 'std' ? String(stdTable.value || '').trim() : String(targetTable.value || '').trim()
  if (!srcConn) return { ok: false, message: '请选择源连接' }
  if (!srcTbl) return { ok: false, message: '请选择源表' }
  if (!dstConn) return { ok: false, message: '请选择目标连接' }
  if (!dstTbl) return { ok: false, message: targetMode.value === 'std' ? '请选择标准表' : '请选择目标表' }

  const rows = targetRows.value
  const emptyConst = rows.filter((r) => r.kind === 'const' && String(r.const ?? '').trim() === '')
  if (emptyConst.length) {
    return { ok: false, message: `常量不能为空（目标字段：${previewNames(emptyConst.map((r) => r.code))}）` }
  }
  const emptyConcat = rows.filter((r) => r.kind === 'concat' && !(Array.isArray(r.concat) && r.concat.length))
  if (emptyConcat.length) {
    return { ok: false, message: `拼接至少要选一个源字段（目标字段：${previewNames(emptyConcat.map((r) => r.code))}）` }
  }

  const fields: Record<string, any>[] = []
  const mappedCodes = new Set<string>()
  for (const r of rows) {
    const type = allowedType(r.map_type)
    let item: Record<string, any> | null = null
    if (r.kind === 'source') {
      const s = String(r.source || '').trim()
      if (s) item = { target: r.code, source: s, type }
    } else if (r.kind === 'const') {
      item = { target: r.code, const: String(r.const ?? ''), type }
    } else if (r.kind === 'concat') {
      const cols = (r.concat || []).map((x) => String(x || '').trim()).filter(Boolean)
      if (cols.length) {
        item = { target: r.code, concat: cols, type }
        const sep = String(r.sep ?? '')
        if (sep) item.sep = sep
      }
    }
    if (!item) continue
    const codeMap = String(r.code_map || '').trim()
    if (codeMap) item.code_map = codeMap
    if (r.cast) item.cast = true
    if (r.not_null) item.not_null = true
    fields.push(item)
    mappedCodes.add(r.code)
  }
  if (!fields.length) return { ok: false, message: '至少配置一个字段映射（把左侧源字段拖到右侧目标字段）' }

  if (sourceColumns.value.length) {
    const known = new Set(sourceColumns.value.map((c) => c.name))
    const stale = new Set<string>()
    for (const f of fields) {
      if (f.source && !known.has(f.source)) stale.add(String(f.source))
      for (const c of (f.concat || [])) if (!known.has(c)) stale.add(String(c))
    }
    if (stale.size) {
      return { ok: false, message: `当前源表里没有这些字段：${previewNames(Array.from(stale))}，请重新分配` }
    }
  }

  const key = rows.filter((r) => r.pk).map((r) => r.code)
  if (!key.length) return { ok: false, message: '至少勾选一个主键字段（主键字段也必须被映射）' }
  const unmappedKey = key.filter((k) => !mappedCodes.has(k))
  if (unmappedKey.length) {
    return { ok: false, message: `主键字段还没有映射：${previewNames(unmappedKey)}` }
  }

  const shardCol = String(shardColumn.value || '').trim()
  if (!shardCol) return { ok: false, message: '请选择分片列（整数列，例如 row_id）' }
  const shardMeta = sourceColumns.value.find((c) => c.name === shardCol)
  if (shardMeta && !isIntColumn(shardMeta)) {
    return { ok: false, message: `分片列必须是整数列（例如 row_id）：${shardCol} 的类型是 ${shardMeta.type || '未知'}` }
  }
  const size = Number(shardSize.value)
  if (!Number.isFinite(size) || size < 1 || size > 10000000) {
    return { ok: false, message: '分片大小需在 1 - 10000000 之间的整数' }
  }

  return {
    ok: true,
    payload: {
      name,
      description: String(dDesc.value || '').trim(),
      source: { connection: srcConn, table: srcTbl },
      target: { connection: dstConn, table: dstTbl },
      key,
      shard: { column: shardCol, size: Math.round(size) },
      fields
    }
  }
}

async function saveMapping() {
  if (!auth.canOperate || saving.value) return
  const built = buildPayload()
  if (!built.ok) {
    ElMessage.warning(built.message)
    return
  }
  saving.value = true
  try {
    const payload = built.payload
    if (editing.value) {
      const targetName = String(job.value || payload.name).trim()
      await api(`/mappings/${encodeURIComponent(targetName)}`, { method: 'PUT', json: payload })
      ElMessage.success('映射已更新')
    } else {
      await api('/mappings', { method: 'POST', json: payload })
      ElMessage.success('映射已保存')
    }
    const savedName = payload.name
    designSnapshot = ''
    mode.value = 'view'
    resetDesigner()
    job.value = savedName
    if (savedName) localStorage.setItem('sg-mapping-job', savedName)
    await loadJobs()
    if (job.value !== savedName) job.value = savedName
    await load()
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

// ---------- 查看模式（原有逻辑） ----------
function srcText(row: any) {
  if (row.kind === 'source') return 'source: ' + row.source
  if (row.kind === 'const') return 'const: ' + row.const
  if (row.kind === 'concat') return 'concat: ' + (row.concat || []).join(' + ') + (row.sep ? `（${row.sep}）` : '')
  return '—'
}

function jobQuery() { return job.value ? `?job=${encodeURIComponent(job.value)}` : '' }

async function loadJobs(pickIfMissing = false) {
  try {
    const r = await api<any>('/jobs')
    jobs.value = (r.items || []).filter((j: any) => j.type === 'mapping')
    if (pickIfMissing && job.value && !jobs.value.some((j: any) => j.id === job.value)) {
      job.value = ''
    }
    if (!job.value && jobs.value.length) {
      const saved = localStorage.getItem('sg-mapping-job')
      const hit = jobs.value.find((j: any) => j.id === saved)
      job.value = hit ? hit.id : jobs.value[0].id
    }
  } catch (e: any) {
    warning.value = e.message
  }
}

function onJobChange() {
  if (job.value) localStorage.setItem('sg-mapping-job', job.value)
  load()
}

async function refreshView() {
  if (loading.value) return
  await loadJobs(true)
  await load()
}

async function load() {
  loading.value = true
  warning.value = ''
  try {
    spec.value = await api<any>('/mapping' + jobQuery())
  } catch (e: any) {
    spec.value = null
    warning.value = e.message
  } finally {
    loading.value = false
  }
}

async function doValidate() {
  busy.value = 'validate'
  try {
    const r = await api<any>('/mapping/validate' + jobQuery(), { method: 'POST', json: {} })
    checks.value = r.checks || []
    checksVisible.value = true
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

async function showDdl() {
  busy.value = 'ddl'
  try {
    const r = await api<any>('/mapping/ddl' + jobQuery(), { method: 'POST', json: {} })
    ddlText.value = (r.stmts || []).map((s: string) => s + ';').join('\n\n')
    ddlVisible.value = true
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

async function applyDdl() {
  try {
    await ElMessageBox.confirm(`在目标库执行 DDL（建表 ${spec.value?.target_table}）？`, '确认', { type: 'warning' })
  } catch { return }
  busy.value = 'apply'
  try {
    const q = jobQuery()
    const url = '/mapping/ddl' + (q ? q + '&apply=1' : '?apply=1')
    const r = await api<any>(url, { method: 'POST', json: {} })
    ElMessage.success(`已执行 ${r.stmts.length} 条 DDL → ${r.target_table}`)
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

async function doSync() {
  try {
    await ElMessageBox.confirm('按映射执行一次同步（含四层对账）？', '确认', { type: 'warning' })
  } catch { return }
  busy.value = 'sync'
  try {
    const r = await api<any>('/mapping/sync' + jobQuery(), { method: 'POST', json: {} })
    const st = r.stats || {}
    if (r.recon_passed) ElMessage.success(`同步完成：批次 ${st.batch_id}，读 ${st.read} 写 ${st.written}；四层对账 PASS`)
    else ElMessage.warning(`同步完成但四层对账未通过：批次 ${st.batch_id}`)
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

onMounted(async () => {
  await loadJobs()
  await load()
})
</script>


<style scoped>
.toolbar { display: flex; gap: 8px; align-items: center; }
.flex-1 { flex: 1 1 auto; }
.head-action { display: inline-flex; flex: none; }
.btn-icon { margin-right: 5px; }
.card-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.hint { color: var(--sg-muted); font-size: 12px; }
.editing-label { color: var(--sg-muted); font-size: 12px; }
.mono { font-family: ui-monospace, Consolas, monospace; font-size: 12px; }
.ddl { background: var(--sg-bg); border: 1px solid var(--sg-line); border-radius: 8px; padding: 12px; max-height: 420px; overflow: auto; font-family: ui-monospace, Consolas, monospace; font-size: 12px; white-space: pre-wrap; }

/* ---------- 设计器 ---------- */
.design-wrap { position: relative; }
.design-card { margin-bottom: 14px; }
.design-top { display: flex; gap: 14px; flex-wrap: wrap; }
.design-top-item { flex: 1 1 260px; min-width: 0; display: flex; flex-direction: column; gap: 4px; }
.top-lbl { font-size: 12px; color: var(--sg-text-2); font-weight: 600; }
.req { color: var(--sg-rose); }
.field-hint { color: var(--sg-muted); font-size: 12px; line-height: 1.5; }

.designer-grid { display: grid; grid-template-columns: minmax(270px, 330px) minmax(0, 1fr); gap: 14px; align-items: start; }
@media (max-width: 1100px) { .designer-grid { grid-template-columns: minmax(0, 1fr); } }

.panel :deep(.el-card__body) { padding: 14px 16px; }
.panel-head { display: flex; align-items: center; gap: 10px; }
.pick-row { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.pick-row > * { flex: 1 1 190px; min-width: 0; }
.option-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-width: 0; }
.option-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.option-meta { color: var(--sg-muted); font-size: 12px; flex-shrink: 0; }
.form-alert { margin: 8px 0; }
.rules-hint { margin-bottom: 10px; font-size: 12.5px; line-height: 1.6; color: var(--sg-muted); }
.rules-hint code { color: var(--sg-text-2); }
.inline-error { display: flex; align-items: center; gap: 8px; margin: 8px 0; }
.inline-error .el-alert { flex: 1 1 auto; }
.list-tip { padding: 22px 8px; color: var(--sg-muted); font-size: 12px; text-align: center; line-height: 1.7; }
.select-tip { padding: 6px 8px; margin-bottom: 6px; border-radius: 8px; background: var(--sg-bg-soft); color: var(--sg-muted); font-size: 12px; line-height: 1.6; }
.select-tip code { color: var(--sg-primary); font-family: ui-monospace, Consolas, monospace; }

.field-list { max-height: 56vh; min-height: 180px; overflow-y: auto; border: 1px solid var(--sg-line); border-radius: 10px; padding: 6px; background: var(--sg-panel-2); }
.src-list { display: flex; flex-direction: column; gap: 2px; }
.src-row { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 6px 8px; border-radius: 8px; border: 1px solid transparent; cursor: grab; user-select: none; }
.src-row:hover { background: var(--sg-primary-soft); }
.src-row.selected { border-color: var(--sg-primary); background: var(--sg-primary-soft); }
.src-row.dragging { opacity: .5; }
.src-name { color: var(--sg-text); font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.src-type { color: var(--sg-muted); font-size: 11px; white-space: nowrap; flex-shrink: 0; }

.mode-tabs { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.mode-tab { appearance: none; border: 1px solid var(--sg-line); background: var(--sg-panel); color: var(--sg-text-2); border-radius: 8px; padding: 5px 12px; font-size: 12px; cursor: pointer; transition: all .15s ease; }
.mode-tab:hover { border-color: var(--sg-primary); color: var(--sg-primary); }
.mode-tab.active { background: var(--sg-primary); border-color: var(--sg-primary); color: #fff; }

.tgt-list { display: flex; flex-direction: column; gap: 8px; max-height: 62vh; }
.tgt-row { border: 1px solid var(--sg-line); border-radius: 10px; padding: 8px 10px; background: var(--sg-panel); display: flex; flex-direction: column; gap: 6px; transition: border-color .15s ease, background .15s ease, box-shadow .15s ease; }
.tgt-row.mapped { border-color: rgba(18, 184, 134, .45); box-shadow: inset 3px 0 0 var(--sg-accent); }
.tgt-row.drag-over { border-color: var(--sg-primary); background: var(--sg-primary-soft); box-shadow: 0 0 0 2px var(--sg-primary-soft); }
.tgt-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-width: 0; }
.tgt-code { color: var(--sg-text); font-weight: 700; }
.tgt-name { font-size: 13px; color: var(--sg-text-2); }
.tgt-note { font-size: 12px; color: var(--sg-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1 1 120px; min-width: 0; }
.tgt-drop { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; min-height: 32px; padding: 4px 8px; border: 1px dashed var(--sg-line-strong); border-radius: 8px; cursor: pointer; background: var(--sg-panel-2); }
.tgt-drop.armed { border-color: var(--sg-primary); background: var(--sg-primary-soft); }
.chip-wrap { display: inline-flex; }
.drop-placeholder { color: var(--sg-muted); font-size: 12px; }
.auto-hint { color: var(--sg-muted); font-size: 11px; }
.stale-hint { color: var(--sg-rose); font-size: 11px; }
.tgt-opts { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.tgt-opts :deep(.el-checkbox) { margin-right: 0; }

.design-foot { margin-top: 14px; }
.foot-row { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
.foot-item { display: flex; align-items: center; gap: 8px; }
.foot-lbl { font-size: 12px; color: var(--sg-text-2); white-space: nowrap; }
.foot-summary { font-size: 12px; color: var(--sg-muted); }
.foot-summary code { color: var(--sg-text-2); }
.foot-summary .warn { color: var(--sg-amber); }
</style>
