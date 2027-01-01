<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { Archive, Download, Trash2 } from '@lucide/vue'
import PrivacyExport from './PrivacyExport.vue'
import PrivacyItems from './PrivacyItems.vue'
import LearningItems from './LearningItems.vue'
import BrowsingControls from './BrowsingControls.vue'
import MyMaterialFeedback from './MyMaterialFeedback.vue'
import { useAccount } from './store'
import './privacy.css'

const route = useRoute()
const account = useAccount()
const sections = [
  { key: 'export', name: '导出数据', icon: Download },
  { key: 'manage', name: '整理与归档', icon: Archive },
  { key: 'bin', name: '回收站', icon: Trash2 },
] as const
const section = computed(() => sections.find(item => item.key === route.query.tab)?.key ?? 'export')
</script>

<template>
  <div class="privacy-page">
    <header class="pr-row pr-between">
      <div>
        <h1>个人数据</h1>
        <p>仅显示当前账号 {{ account.session?.account.username }} 的学习内容。</p>
      </div>
      <RouterLink class="secondary" to="/account">我的账号</RouterLink>
    </header>
    <nav aria-label="个人数据操作" class="pr-nav">
      <RouterLink v-for="item in sections" :key="item.key" custom
        :to="{ path: '/privacy', query: { tab: item.key } }" v-slot="{ href, navigate }">
        <a :href="href" :aria-current="section === item.key ? 'page' : undefined" @click="navigate">
        <component :is="item.icon" :size="17" aria-hidden="true" />{{ item.name }}
        </a>
      </RouterLink>
    </nav>
    <template v-if="account.session?.learning_mode?.member">
      <BrowsingControls v-if="section === 'manage'" />
      <MyMaterialFeedback v-if="section === 'manage'" />
      <LearningItems v-if="section !== 'export'" :key="'items-' + section" :bin="section === 'bin'" />
    </template>
    <PrivacyExport v-if="section === 'export'" />
    <PrivacyItems v-else :key="section" :bin="section === 'bin'" />
    <aside class="pr-bottom">
      <h2>注销前，先保留需要的内容</h2>
      <p>在<RouterLink to="/account">我的账号</RouterLink>中确认注销后会退出所有设备，停止分析和排程。
        7 天内可在登录页重新验证并撤销申请。期满后，账号和回收站内容将一起清理。</p>
    </aside>
  </div>
</template>
