import { isNativeMobileRuntime } from "../core/runtime/RuntimeProvider";
import { appFeatures } from "./projectConfig";
import { entityConfigs } from "./entities";
import { useSessionStore } from "../stores/session";

export type MenuSection = "dashboard" | "cadastro" | "sistema" | "ferramentas" | "documentacao";

export interface MenuItemConfig {
  title: string;
  route: string;
  permission?: string;
  alternativePermission?: string;
  feature?: keyof typeof appFeatures;
  section: MenuSection;
  eyebrow?: string;
  description?: string;
  desktopOnly?: boolean;
}

export const menuItems: MenuItemConfig[] = [
  { title: "Dashboard", route: "/", permission: "dashboard:view", section: "dashboard" },

  { title: "Empresas", route: "/empresas", permission: "empresas:view", section: "cadastro" },
  ...Object.values(entityConfigs).map((entity) => ({
    title: entity.title,
    route: entity.route,
    permission: "cadastros:view",
    feature: "genericEntities" as keyof typeof appFeatures,
    section: "cadastro" as MenuSection,
  })),

  { title: "Usuários", route: "/usuarios", permission: "usuarios:view", section: "sistema" },
  { title: "Perfis de usuários", route: "/perfis", permission: "perfis:view", section: "sistema" },
  { title: "Logs", route: "/logs", permission: "config:view", feature: "logs", section: "sistema" },
  { title: "Licenciamento", route: "/licenciamento", permission: "config:view", feature: "licensing", section: "sistema" },
  { title: "Diagnósticos", desktopOnly: true, route: "/runtime", permission: "config:view", alternativePermission: "sync:view", section: "sistema" },

  { title: "Documentação da API", desktopOnly: true, route: "/documentacao/scalar", permission: "config:view", feature: "scalarDocs", section: "documentacao" },
  { title: "Sincronização", route: "/sincronizacao", permission: "sync:view", feature: "sync", section: "ferramentas" },
  { title: "Documentos", route: "/documentos", permission: "sync:view", feature: "sync", section: "ferramentas", desktopOnly: true },
  { title: "Configurações", route: "/configuracoes", permission: "config:manage", feature: "sync", section: "sistema", desktopOnly: true },
  { title: "Serviço Windows", route: "/servico-windows", permission: "config:view", feature: "windowsService", section: "sistema", desktopOnly: true },
  { title: "Ficha técnica", route: "/ficha-tecnica", permission: "config:view", feature: "technicalSheet", section: "ferramentas" },

  { title: "Sobre", route: "/sobre", feature: "about", section: "documentacao" },
  { title: "Guia do usuário", route: "/documentacao/guia", feature: "userGuide", section: "documentacao" },
];

export function isFeatureEnabled(feature?: keyof typeof appFeatures): boolean {
  return feature ? appFeatures[feature] !== false : true;
}

export function visibleMenuItems(): MenuItemConfig[] {
  const nativeMobile = isNativeMobileRuntime();
  const session = useSessionStore();
  return menuItems.filter((item) => isFeatureEnabled(item.feature) && !(nativeMobile && item.desktopOnly))
    .map(item => item.alternativePermission && session.can(item.alternativePermission)
      ? { ...item, permission: item.alternativePermission } : item);
}


export function findMenuItemByRoute(route: string): MenuItemConfig | undefined {
  const normalize = (value: string) => {
    const clean = (value || "/").replace(/\/+$/, "");
    return clean || "/";
  };

  const target = normalize(route);
  return visibleMenuItems().find((item) => normalize(item.route) === target);
}
