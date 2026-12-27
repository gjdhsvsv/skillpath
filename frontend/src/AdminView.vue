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
    <div class="guide-line" aria-label="管理功能">
      <RouterLink v-for="tab in tabs" :key="tab.key" :class="active === tab ? 'primary' : 'secondary'"
        :aria-current="active === tab ? 'page' : undefined" :to="{path:'/admin', query:{tab:tab.key}}">
        {{ tab.name }}
      </RouterLink>
    </div>
    <component :is="active.page" />
  </section>
</template>
