import { ref, shallowRef } from 'vue';

export const installPrompt = shallowRef(null);
export const standalone = ref(false);
export const canInstall = ref(false);

export function initPwa() {
  if (!window.isSecureContext || !('serviceWorker' in navigator) || window.pywebview || window.__TAURI_INTERNALS__) return;
  const mode = window.matchMedia('(display-mode: standalone)');
  const refresh = () => { standalone.value = mode.matches || navigator.standalone === true; };
  refresh();
  mode.addEventListener?.('change', refresh);
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    installPrompt.value = event;
  });
  window.addEventListener('appinstalled', () => {
    installPrompt.value = null;
    standalone.value = true;
  });
  if (!import.meta.env.PROD) return;
  navigator.serviceWorker.register('/sw.js', { scope: '/', updateViaCache: 'none' })
    .then(() => navigator.serviceWorker.ready)
    .then(() => { canInstall.value = true; })
    .catch(() => { /* Installation is optional, normal application remains usable. */ });
}

export async function promptInstallation() {
  const event = installPrompt.value;
  if (!event) return false;
  installPrompt.value = null;
  await event.prompt();
  const result = await event.userChoice;
  if (result?.outcome === 'accepted') standalone.value = true;
  return true;
}
