<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useAccount } from './store'
import { isPilotReadOnly } from './pilot'
import GoalView from './GoalView.vue'
import DiscoveryView from './DiscoveryView.vue'

const account = useAccount()
const route = useRoute()
// The first successful save adds ?draft= to the URL. Keep this editor alive
// for its own ID, but mount a fresh one when opening another saved draft.
const draftKey = computed(() => typeof route.query.draft === 'string' ? route.query.draft : crypto.randomUUID())
</script>

<template>
  <DiscoveryView v-if="(account.session?.learning_mode?.features?.includes('discovery_v2') || isPilotReadOnly(account.session?.learning_mode)) && route.query.draft === undefined"
    :key="route.fullPath" />
  <GoalView v-else :key="draftKey" :new-draft-key="draftKey" />
</template>
