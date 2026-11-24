import type { MenuItemConfig } from "../../config/navigation";
import {
  isTauriRuntime,
  isNativeMobileRuntime,
} from "../../core/runtime/RuntimeProvider";
import { snapshot } from "./agent";

export const syncMenu: MenuItemConfig[] = [
  { title: "Fila e histórico", route: "/fila", permission: "sync:view" },
  {
    title: "Conexão com o Escritura",
    route: "/conexao",
    permission: "config:manage",
  },
  {
    title: "Pastas monitoradas",
    route: "/pastas",
    permission: "config:manage",
  },
  {
    title: "Origens de documentos",
    route: "/origens",
    permission: "config:manage",
  },
  {
    title: "Inicialização do agente",
    route: "/inicializacao",
    permission: "config:manage",
  },
  {
    title: "Relatórios de sincronização",
    route: "/relatorios",
    permission: "sync:view",
  },
  { title: "Apuração documental", route: "/apuracao", permission: "sync:view" },
  {
    title: "Diagnóstico do sincronizador",
    route: "/diagnostico",
    permission: "sync:view",
  },
  {
    title: "Atualizações do agente",
    route: "/atualizacoes",
    permission: "config:manage",
  },
].map((item) => ({
  ...item,
  section: "ferramentas",
  desktopOnly: true,
  feature: "sync",
}));
export function visibleInAgent(route: string) {
  return (
    !syncMenu.some((item) => item.route === route) ||
    (isTauriRuntime() &&
      !isNativeMobileRuntime() &&
      (route !== "/apuracao" || snapshot.value?.local_analytics === true))
  );
}
