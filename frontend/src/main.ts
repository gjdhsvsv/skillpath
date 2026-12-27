import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import LoginView from './LoginView.vue'
import WorkspaceView from './WorkspaceView.vue'
import ExercisesView from './ExercisesView.vue'
import GoalView from './GoalView.vue'
import CalendarView from './CalendarView.vue'
import RecordsView from './RecordsView.vue'
import { client, status } from './api'
import { useAccount } from './store'
import './style.css'
import './study.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/workspace' },
    { path: '/login', component: LoginView },
    { path: '/workspace', component: WorkspaceView },
    { path: '/calendar', component: CalendarView },
    { path: '/records', component: RecordsView },
    { path: '/exercises', component: ExercisesView },
    { path: '/goals/new', component: GoalView },
    { path: '/goals/:id', component: GoalView },
    { path: '/:pathMatch(.*)*', redirect: '/workspace' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

const app = createApp(App)
app.use(createPinia())
const account = useAccount()
client.interceptors.request.use(config => {
  // Bind private reads to the page's session even if another tab changed the cookie.
  if (account.session && config.method === 'get' && config.url !== '/auth/session' &&
      config.url?.startsWith('/') && !config.url.startsWith('//')) {
    config.headers.set('X-CSRF-Token', account.session.csrf_token)
  }
  return config
}, undefined, { synchronous: true })
const initial = account.enter()
router.beforeEach(async (to, from) => {
  await initial
  if (from.matched.length && from.path !== '/login' && to.path !== from.path && account.session) {
    if (account.locked || account.busy) return false
    await account.revalidate(to.path === '/workspace')
    if (account.locked) return false
  }
  if (account.locked && !account.session) return !from.matched.length
  if (to.path !== '/login' && !account.session) return '/login'
  if (to.path === '/login' && account.session) return '/workspace'
})
client.interceptors.response.use(undefined, (err) => {
  if (account.session && !account.locked && err.config?.url !== '/auth/session' &&
      (status(err) === 401 || err.response?.data?.error?.code === 'CSRF_INVALID')) {
    void account.revalidate().then(() => {
      if (!account.session) void router.replace('/login')
    })
  }
  return Promise.reject(err)
})
app.use(router)
app.mount('#app')
