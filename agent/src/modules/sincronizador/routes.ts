import type { RouteRecordRaw } from "vue-router";
import { companyLocation, companySections, syncLocation } from "./navigation";

export const syncRoutes: RouteRecordRaw[] = [
  { path: "fila", redirect: to => syncLocation("arquivos", to.query) },
  { path: "relatorios", redirect: () => syncLocation("relatorios") },
  { path: "apuracao", redirect: () => syncLocation("apuracao") },
  { path: "diagnostico", redirect: "/runtime" },
  ...Object.entries(companySections).map(([path, section]) => ({
    path: path.slice(1), redirect: () => companyLocation(section),
  })),
];
