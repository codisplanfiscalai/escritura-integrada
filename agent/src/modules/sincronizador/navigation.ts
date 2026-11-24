import type { LocationQueryRaw, RouteLocationRaw } from "vue-router";
import { isNativeMobileRuntime, isTauriRuntime } from "../../core/runtime/RuntimeProvider";

export const desktopAgent = () => isTauriRuntime() && !isNativeMobileRuntime();

// Endereços guardados pelas versões anteriores passam pela mesma ficha de empresa.
export const companySections = {
  "/conexao": "conexao",
  "/pastas": "pastas",
  "/origens": "origens",
  "/inicializacao": "monitor",
  "/sistema": "parametros",
  "/sistema/banco": "banco",
  "/integracoes": "integracoes",
  "/api-interna": "api",
  "/webhooks": "webhook",
  "/websocket": "websocket",
  "/atualizacoes": "atualizacoes",
} as const;

export type CompanySection = (typeof companySections)[keyof typeof companySections];

export function companyLocation(section: CompanySection): RouteLocationRaw {
  return { path: "/empresas", query: { configurar: section } };
}

export function syncLocation(tab: string, query: LocationQueryRaw = {}): RouteLocationRaw {
  return { path: "/sincronizacao", query: { ...query, aba: tab } };
}
