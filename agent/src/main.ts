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
import PreferencesPage from './pages/PreferencesPage.vue'
import ReportsPage from './pages/ReportsPage.vue'
import UsersPage from './pages/UsersPage.vue'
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
        {
          path: 'relatorios',
          component: ReportsPage,
          props: { analysis: false },
        },
        { path: 'apuracao', component: ReportsPage, props: { analysis: true } },
        {
          path: 'origens',
          component: PreferencesPage,
          props: { sources: true },
        },
        {
          path: 'inicializacao',
          component: PreferencesPage,
          props: { sources: false },
        },
        { path: 'usuarios', component: UsersPage },
        { path: 'fila', component: QueuePage },
        { path: 'conexao', component: PairPage },
        { path: 'pastas', component: FoldersPage },
        { path: 'diagnostico', component: DiagnosticsPage },
        { path: 'atualizacoes', component: UpdatesPage },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})
createApp(App).use(router).mount('#app')
