import type { RouteRecordRaw } from "vue-router";
import { syncMenu } from "./navigation";
import PairPage from "./pages/PairPage.vue";
import FoldersPage from "./pages/FoldersPage.vue";
import QueuePage from "./pages/QueuePage.vue";
import ReportsPage from "./pages/ReportsPage.vue";
import DiagnosticsPage from "./pages/DiagnosticsPage.vue";
import UpdatesPage from "./pages/UpdatesPage.vue";
import PreferencesPage from "./pages/PreferencesPage.vue";

const pages: Record<
  string,
  { component: RouteRecordRaw["component"]; props?: Record<string, boolean> }
> = {
  "/fila": { component: QueuePage },
  "/conexao": { component: PairPage },
  "/pastas": { component: FoldersPage },
  "/origens": { component: PreferencesPage, props: { sources: true } },
  "/inicializacao": { component: PreferencesPage, props: { sources: false } },
  "/relatorios": { component: ReportsPage, props: { analysis: false } },
  "/apuracao": { component: ReportsPage, props: { analysis: true } },
  "/diagnostico": { component: DiagnosticsPage },
  "/atualizacoes": { component: UpdatesPage },
};
export const syncRoutes: RouteRecordRaw[] = syncMenu.map((item) => ({
  path: item.route.slice(1),
  component: pages[item.route].component!,
  props: pages[item.route].props,
  meta: {
    feature: "sync",
    permission: item.permission,
    desktopOnly: true,
    agent: true,
  },
}));
