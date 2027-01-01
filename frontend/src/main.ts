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
import { afterLogin, rememberBookmark } from './lesson'
import './style.css'
import './study.css'
import './guide.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/workspace' },
    { path: '/login', component: LoginView },
    { path: '/home', redirect: '/workspace' },
    { path: '/workspace', component: WorkspaceView, meta: { title: '学习首页' } },
    { path: '/explore', component: () => import('./DiscoveryView.vue'), meta: { title: '探索方向' } },
    { path: '/profile', component: () => import('./AccountView.vue'), meta: { title: '学习档案' } },
    { path: '/settings', component: () => import('./AccountView.vue'), meta: { title: '个人设置' } },
    { path: '/analysis', component: () => import('./AnalysisView.vue'), meta: { title: '学习分析' } },
    { path: '/calendar', component: CalendarView },
    { path: '/records', component: RecordsView },
    { path: '/history', component: () => import('./HistoryView.vue'), meta: { title: '学习回顾' } },
    { path: '/search', component: () => import('./SearchView.vue'), meta: { title: '检索学习内容' } },
    { path: '/exercises', component: ExercisesView },
    { path: '/goals', component: () => import('./GoalsView.vue'), meta: { title: '全部目标' } },
    { path: '/knowledge', component: () => import('./KnowledgeView.vue'), meta: { title: '知识图谱' } },
    { path: '/resources', component: () => import('./LibraryView.vue'), meta: { title: '学习资源库' } },
    { path: '/journals', component: () => import('./JournalView.vue'), meta: { title: '日志与补录' } },
    { path: '/outcomes', component: () => import('./OutcomesView.vue'), meta: { title: '学习成果' } },
    { path: '/account', component: () => import('./AccountView.vue'), meta: { title: '我的账号' } },
    { path: '/services', component: () => import('./ServicesView.vue'), meta: { title: 'AI 授权与活动' } },
    { path: '/privacy', component: () => import('./PrivacyView.vue'), meta: { title: '数据与回收站' } },
    { path: '/admin', component: () => import('./AdminView.vue'), meta: { title: '管理中心' } },
    { path: '/goals/new', component: () => import('./GoalStart.vue'), meta: { title: '新建学习目标' } },
    { path: '/goals/:id/learn', component: () => import('./LessonView.vue'), meta: { title: '步骤学习' } },
    { path: '/goals/:id/review', component: () => import('./LessonReview.vue'), meta: { title: '目标回看' } },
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
    const owner = account.session
    await account.revalidate(to.path === '/workspace', 'navigation')
    if (account.locked || account.busy || (account.session && account.session !== owner)) return false
  }
  if (account.locked && !account.session) return !from.matched.length
  if (to.path !== '/login' && !account.session) {
    rememberBookmark(to.path, to.query, to.hash)
    return '/login'
  }
  if (to.path === '/login' && account.session) return afterLogin()
  if (to.path === '/explore' && !account.session?.learning_mode?.member) return '/goals/new'
  if (['/history','/search'].includes(to.path) && !account.session?.learning_mode?.member) return '/workspace'
  if (to.path === '/admin' && account.session?.account.role !== 'admin') return '/workspace'
})
client.interceptors.response.use(undefined, (err) => {
  // A pending navigation must not mask a failed private request from the current page.
  if (account.session && !account.concealed && err.config?.url !== '/auth/session' &&
      (status(err) === 401 || err.response?.data?.error?.code === 'CSRF_INVALID')) {
    void account.revalidate().then(() => {
      if (!account.session) void router.replace('/login')
    })
  }
  return Promise.reject(err)
})
app.use(router)
app.mount('#app')
