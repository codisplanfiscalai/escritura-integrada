import { user, snapshot } from '../services/agent'
export type MenuSection = 'operacao' | 'instalacao'
interface MenuItem {
  title: string
  route: string
  icon: string
  section: MenuSection
  description: string
}
const menu: MenuItem[] = [
  {
    title: 'Visão geral',
    route: '/',
    icon: 'home',
    section: 'operacao',
    description: 'Atividade da sincronização',
  },
  {
    title: 'Fila e histórico',
    route: '/fila',
    icon: 'sync',
    section: 'operacao',
    description: 'Arquivos, tentativas e recibos',
  },
  {
    title: 'Diagnóstico',
    route: '/diagnostico',
    icon: 'activity',
    section: 'operacao',
    description: 'Serviço, pastas e ocorrências',
  },
  {
    title: 'Conexão com o Escritura',
    route: '/conexao',
    icon: 'plug',
    section: 'instalacao',
    description: 'Servidor e estabelecimento autorizado',
  },
  {
    title: 'Pastas monitoradas',
    route: '/pastas',
    icon: 'docs',
    section: 'instalacao',
    description: 'Pastas de origem dos documentos',
  },
  {
    title: 'Atualizações',
    route: '/atualizacoes',
    icon: 'shield',
    section: 'instalacao',
    description: 'Versões e assinatura do distribuidor',
  },
]
menu.push(
  {
    title: 'Relatórios de sincronização',
    route: '/relatorios',
    icon: 'docs',
    section: 'operacao',
    description: 'Volumes por período, origem e situação',
  },
  {
    title: 'Apuração documental',
    route: '/apuracao',
    icon: 'dashboard',
    section: 'operacao',
    description: 'CBS e IBS nos documentos desta instalação',
  },
  {
    title: 'API e webhook',
    route: '/origens',
    icon: 'plug',
    section: 'instalacao',
    description: 'Receber documentos de aplicações locais',
  },
  {
    title: 'Inicialização e serviço',
    route: '/inicializacao',
    icon: 'settings',
    section: 'instalacao',
    description: 'Execução, intervalo e tipos de arquivo',
  },
  {
    title: 'Usuários e segurança',
    route: '/usuarios',
    icon: 'shield',
    section: 'instalacao',
    description: 'Acesso ao painel do cliente',
  },
)
export const visibleMenuItems = () =>
  menu.filter(
    (i) =>
      (i.route != '/apuracao' || snapshot.value?.local_analytics) &&
      (user.value?.admin ||
        i.section === 'operacao' ||
        i.route === '/usuarios'),
  )
export const findMenuItemByRoute = (route: string) =>
  menu.find((item) => item.route === route)
