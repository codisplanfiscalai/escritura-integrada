import { createApp } from 'vue'
import { createRouter, createWebHashHistory } from 'vue-router'
import App from './App.vue'
import AppLayout from './layouts/AppLayout.vue'
import DashboardPage from './pages/DashboardPage.vue'
import QueuePage from './pages/QueuePage.vue'
import PairPage from './pages/PairPage.vue'
import FoldersPage from './pages/FoldersPage.vue'
import DiagnosticsPage from './pages/DiagnosticsPage.vue'
import UpdatesPage from './pages/UpdatesPage.vue'
import './styles.css'
import './sync.css'
const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    {
      path: '/',
      component: AppLayout,
      children: [
        { path: '', component: DashboardPage },
        { path: 'fila', component: QueuePage },
        { path: 'pareamento', component: PairPage },
        { path: 'pastas', component: FoldersPage },
        { path: 'diagnostico', component: DiagnosticsPage },
        { path: 'atualizacoes', component: UpdatesPage },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})
createApp(App).use(router).mount('#app')
