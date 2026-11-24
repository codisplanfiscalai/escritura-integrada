import { computed, ref } from 'vue'
import { invoke } from '@tauri-apps/api/core'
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
  path: string | null
  size: number | null
  noticed: number | null
  hold: string | null
  processing: string | null
  detail: string | null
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
  daily: { day: string; count: number }[]
}
export const snapshot = ref<State | null>(null)
export const failure = ref('')
export interface User {
  login: string
  admin: boolean
}
export const user = ref<User | null>(null),
  initialized = ref(true)
let epoch = 0
export async function session() {
  const s = await invoke<{ initialized: boolean; user: User | null }>(
    'session_state',
  )
  initialized.value = s.initialized
  if (!s.user && user.value) await lock(false)
  else user.value = s.user
}
export async function lock(native = true) {
  epoch++
  user.value = null
  snapshot.value = null
  failure.value = ''
  if (native) await invoke('sign_out')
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
      if (rev === epoch) failure.value = String(e)
    })
    .finally(() => {
      inflight = null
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
