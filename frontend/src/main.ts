import { createApp } from 'vue'
import { createPinia } from 'pinia'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import LoginView from './LoginView.vue'
import WorkspaceView from './WorkspaceView.vue'
import ExercisesView from './ExercisesView.vue'
import { useAccount } from './store'
import './style.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/workspace' },
    { path: '/login', component: LoginView },
    { path: '/workspace', component: WorkspaceView },
    { path: '/exercises', component: ExercisesView },
    { path: '/:pathMatch(.*)*', redirect: '/workspace' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

const app = createApp(App)
app.use(createPinia())
const account = useAccount()
const initial = account.enter()
router.beforeEach(async (to) => {
  await initial
  if (to.path !== '/login' && !account.session) return '/login'
  if (to.path === '/login' && account.session) return '/workspace'
})
app.use(router)
app.mount('#app')
