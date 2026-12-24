<template>
  <div class="page more-page">
    <div class="page-head">
      <div>
        <h2>更多功能</h2>
        <div class="desc">按需使用：开发、调度、治理和数据服务</div>
      </div>
    </div>

    <div class="group-list">
      <section
        v-for="group in visibleGroups"
        :key="group.key"
        class="group"
        :aria-labelledby="`group-${group.key}`"
      >
        <div class="group-head">
          <span class="group-icon">
            <el-icon :size="18"><component :is="group.icon" /></el-icon>
          </span>
          <div class="group-copy">
            <h3 :id="`group-${group.key}`">{{ group.label }}</h3>
            <p>{{ group.desc }}</p>
          </div>
        </div>

        <div class="group-grid">
          <router-link
            v-for="item in group.items"
            :key="item.path"
            :to="item.path"
            class="tool"
            :title="item.label"
          >
            <span class="tool-icon">
              <el-icon :size="16"><component :is="item.icon" /></el-icon>
            </span>
            <span class="tool-copy">
              <b>{{ item.label }}</b>
              <span>{{ item.desc }}</span>
            </span>
            <el-icon class="tool-arrow" :size="14"><ArrowRight /></el-icon>
          </router-link>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ArrowRight } from '@element-plus/icons-vue'
import { advancedGroups, type AdvancedGroup } from '@/nav'
import { useAuth } from '@/stores/auth'

const auth = useAuth()

const visibleGroups = computed<AdvancedGroup[]>(() =>
  advancedGroups
    .filter(group => !group.admin || auth.isAdmin)
    .map(group => ({
      ...group,
      items: group.items.filter(item => !item.admin || auth.isAdmin)
    }))
    .filter(group => group.items.length > 0)
)
</script>

<style scoped>
.more-page {
  padding-bottom: 24px;
}

.group-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.group {
  display: grid;
  grid-template-columns: 176px minmax(0, 1fr);
  gap: 18px;
  align-items: start;
  padding: 14px 16px;
  border: 1px solid var(--sg-line);
  border-radius: 12px;
  background: var(--sg-panel);
}

.group-head {
  min-width: 0;
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding-top: 2px;
}

.group-icon {
  width: 32px;
  height: 32px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 9px;
  background: var(--sg-primary-soft);
  color: var(--sg-primary);
}

.group-copy {
  min-width: 0;
}

.group-copy h3 {
  margin: 0;
  color: var(--sg-text);
  font-size: 14px;
  font-weight: 700;
  line-height: 1.45;
}

.group-copy p {
  margin: 4px 0 0;
  color: var(--sg-muted);
  font-size: 11.5px;
  line-height: 1.5;
}

.group-grid {
  min-width: 0;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}

.tool {
  min-width: 0;
  min-height: 56px;
  padding: 8px 9px;
  display: flex;
  align-items: center;
  gap: 9px;
  border: 1px solid var(--sg-line);
  border-radius: 10px;
  background: var(--sg-panel-2);
  color: var(--sg-text);
  text-decoration: none;
  transition: border-color .15s ease, background .15s ease, transform .15s ease;
}

.tool:hover {
  border-color: var(--sg-line-strong);
  background: var(--sg-bg-soft);
  transform: translateY(-1px);
}

.tool:focus-visible {
  outline: 2px solid var(--sg-primary);
  outline-offset: 2px;
}

.tool-icon {
  width: 29px;
  height: 29px;
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 8px;
  background: var(--sg-panel);
  color: var(--sg-primary);
}

.tool-copy {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.tool-copy b {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--sg-text);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.35;
}

.tool-copy span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--sg-muted);
  font-size: 11.5px;
  line-height: 1.35;
}

.tool-arrow {
  flex: none;
  margin-left: auto;
  color: var(--sg-muted);
  opacity: .55;
  transition: color .15s ease, opacity .15s ease, transform .15s ease;
}

.tool:hover .tool-arrow {
  color: var(--sg-primary);
  opacity: 1;
  transform: translateX(2px);
}

@media (max-width: 1040px) {
  .group {
    grid-template-columns: 1fr;
    gap: 10px;
  }
}

@media (max-width: 720px) {
  .group-grid {
    grid-template-columns: 1fr;
  }
}
</style>
