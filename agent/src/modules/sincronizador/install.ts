import { watch } from "vue";
import type { Pinia } from "pinia";
import type { Router } from "vue-router";
import { listen } from "@tauri-apps/api/event";
import { invoke } from "@tauri-apps/api/core";
import {
  isNativeMobileRuntime,
  isTauriRuntime,
} from "../../core/runtime/RuntimeProvider";
import { useSessionStore } from "../../stores/session";
import { clearSnapshot, refresh } from "./agent";
import "./module.css";

export function installSync(pinia: Pinia, router: Router) {
  if (!isTauriRuntime() || isNativeMobileRuntime()) return;
  const session = useSessionStore(pinia);
  async function update() {
    if (!session.isAuthenticated || !session.can("sync:view")) return;
    await refresh();

  }
  watch(
    () => session.sessionToken,
    () => {
      clearSnapshot();
      void update();
    },
  );
  void listen("session-locked", () => {
    session.clearAuthState();
    clearSnapshot();
    void router.replace("/login");
  });
  router.afterEach(() => {
    void update();
  });
  window.setInterval(() => void update(), 3000);
  void router.isReady().then(() => invoke("frontend_ready"));
}
