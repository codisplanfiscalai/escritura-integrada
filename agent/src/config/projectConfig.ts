export type SidebarDefaultState = "expanded" | "collapsed";
export type MenuBehavior = "single-open" | "multi-open" | "free";
export type SubmenuVisualMode = "default" | "tree" | "compact" | "indented";
export type WorkspaceTabsMode = "enabled" | "disabled";
import manifest from '../../package.json';
export const projectConfig = {
  app: { name: 'Escritura Sync', shortName: 'ES', productName: 'Escritura Sync', windowTitle: 'Escritura Sync', subtitle: 'Escritura Integrada', description: 'Sincronização de documentos fiscais', version: manifest.version, identifier: 'br.com.codisplan.escritura.sync', developer: 'Codisplan', localDataDir: 'EscrituraSync', storagePrefix: 'escritura-sync' },
  sidebar: {
    defaultState: "expanded" as SidebarDefaultState,
    allowCollapse: true,
    menuBehavior: "multi-open" as MenuBehavior,
    keepActiveParentExpanded: true,
    collapsePreviousOnNewSelection: true,
    persistUserMenuState: true,
    showSubmenuTreeLine: true,
    submenuVisualMode: "tree" as SubmenuVisualMode,
  },
  workspace: {
    tabsMode: "enabled" as WorkspaceTabsMode,
    persistTabs: true,
    maxTabs: 12,
    mobileTabs: false,
    mobileBreakpoint: 900,
  },
 };
export const { sidebar: sidebarConfig, workspace: workspaceConfig } = projectConfig;
