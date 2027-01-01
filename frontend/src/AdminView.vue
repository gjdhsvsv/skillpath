<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import AdminUsers from './AdminUsers.vue'
import AdminKnowledge from './AdminKnowledge.vue'
import AdminMaterials from './AdminMaterials.vue'
import AdminServices from './AdminServices.vue'

const tabs = [
  { key:'users', name:'账号与邀请', page:AdminUsers },
  { key:'knowledge', name:'知识维护', page:AdminKnowledge },
  { key:'materials', name:'资源审核', page:AdminMaterials },
  { key:'services', name:'服务管理', page:AdminServices },
]
const route = useRoute()
const active = computed(() => tabs.find(t => t.key === route.query.tab) ?? tabs[0])
</script>

<template>
  <section>
    <div class="section-title">
      <div><p class="caption">受邀账号 · 公共资料 · 服务配置</p><h1>管理中心</h1></div>
    </div>
    <nav class="admin-tabs" aria-label="管理功能">
      <RouterLink v-for="tab in tabs" :key="tab.key"
        :aria-current="active === tab ? 'page' : undefined" :to="{path:'/admin', query:{tab:tab.key}}">
        {{ tab.name }}
      </RouterLink>
    </nav>
    <component :is="active.page" />
  </section>
</template>

<style scoped>
.admin-tabs { display: flex; gap: 22px; border-bottom: 1px solid var(--border); margin-bottom: 24px; }
.admin-tabs a {
  display: grid; place-items: center; padding: 8px 10px; min-height: 46px;
  color: var(--muted); border-bottom: 3px solid transparent;
}
.admin-tabs a:hover { color: var(--green); background: var(--soft); }
.admin-tabs [aria-current=page] { color: var(--green); font-weight: 600; border-color: currentColor; }
@media (max-width: 560px) {
  .admin-tabs { display: grid; grid-template-columns: 1fr 1fr; gap: 0; margin-bottom: 18px; }
  .admin-tabs [aria-current=page] { background: var(--soft); }
}
</style>
