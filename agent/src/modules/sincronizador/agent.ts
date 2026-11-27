import { computed, ref } from 'vue'
import { invokeCommand as invoke } from '../../services/tauri'
import { useSessionStore } from '../../stores/session'
export interface Config {
  url: string
  company: number
  est: string
  token: string
  dirs: string[]
}
export interface Entry {
  id: string
  name: string
  receipt: string | null
  error: string | null
  tries: number
  next: number
  delivered: number | null
  kind: string | null
  doc: string | null
  origins?: string[]
  path: string | null
  size: number | null
  noticed: number | null
  hold: string | null
  processing: string | null
  detail: string | null
  competence?: string | null
}
export interface Folder {
  path: string
  checked: number
  count: number
  added: number
  detail: string
}
export interface State {
  version: string
  company_name: string
  local_analytics: boolean
  config: Config | null
  paused: boolean
  recursive: boolean
  worker_running: boolean
  worker_pid: number
  heartbeat: number
  scanned: number
  contact: number
  net: string
  net_until: number
  reviews: number
  counts: {
    total: number
    delivered: number
    pending: number
    error: number
    last_delivery: number | null
  }
  last: { name: string; receipt: string } | null
  files: Entry[]
  folders: Folder[]
  origins?: { origin: string; captured: number; delivered: number; pending: number; errors: number; last_capture: number | null }[]
  daily: { day: string; count: number }[]
}
export const snapshot = ref<State | null>(null)
export const failure = ref('')
export const user = computed(() => {
  const auth=useSessionStore()
  return auth.user ? {login:auth.user.login,admin:auth.can('config:manage')} : null
})
let epoch=0
export function clearSnapshot() {
  epoch++; snapshot.value=null; failure.value=''; inflight=null
}
let inflight: Promise<void> | null = null
export function refresh(): Promise<void> {
  if (!user.value) return Promise.resolve()
  const rev = epoch
  if (inflight) return inflight
  inflight = invoke<State>('status')
    .then((value) => {
      if (rev !== epoch || !user.value) return
      snapshot.value = value
      failure.value = ''
    })
    .catch((e) => {
      if (rev === epoch) { snapshot.value = null; failure.value = String(e) }
    })
    .finally(() => {
      if (rev === epoch) inflight = null
    })
  return inflight
}
export const workerLabel = computed(() =>
  snapshot.value?.paused
    ? 'Pausado'
    : snapshot.value?.worker_running
      ? 'Monitor ativo'
      : 'Aguardando monitor',
)
export function date(ts: number | null | undefined) {
  return ts
    ? new Date(ts * 1000).toLocaleString('pt-BR', {
        dateStyle: 'short',
        timeStyle: 'short',
      })
    : '—'
}
export function cnpj(id: string) {
  return id.replace(/^(.{2})(.{3})(.{3})(.{4})(.{2})$/, '$1.$2.$3/$4-$5')
}
export function formatCompetence(value?: string | null) {
  return value?.split(', ').map(month => /^\d{4}-\d{2}$/.test(month)
    ? month.slice(5) + '/' + month.slice(0, 4)
    : month).join(', ') || 'Não identificada'
}
export function pathLabel(path: string) {
  return path.replace(/^\\\\\?\\UNC\\/i, '\\\\').replace(/^\\\\\?\\/, '')
}
const network: Record<string, string> = {
  online: 'Servidor acessível',
  credencial: 'Verificar credencial',
  limite: 'Limite de consultas',
  indisponivel: 'Servidor indisponível',
  sem_resposta: 'Sem confirmação do servidor',
}
export function networkLabel(net: string) {
  return network[net] || 'Aguardando contato'
}
const processing: Record<string, string> = {
  aguardando: 'Aguardando análise',
  fila: 'Em processamento',
  disponivel: 'Disponível no Escritura',
  concluido: 'Concluído',
  evento: 'Evento recebido',
  aguardando_xml: 'Aguardando XML',
  revisao: 'Revisão no Escritura',
  parcial: 'Revisão parcial',
}
export function stateLabel(e: Entry) {
  return e.receipt
    ? processing[e.processing || ''] || 'Recebido pelo Escritura'
    : e.hold
      ? 'Revisar envio'
      : e.error
        ? 'Nova tentativa'
        : 'Na fila'
}
export async function command(action: string, sha?: string) {
  await invoke('control', { action, sha })
  await refresh()
}
export async function chooseFolder() {
  return await invoke<string | null>('folder')
}
export { invoke }
