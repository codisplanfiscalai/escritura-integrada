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
    title: 'Pareamento',
    route: '/pareamento',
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
export const visibleMenuItems = () => menu
export const findMenuItemByRoute = (route: string) =>
  menu.find((item) => item.route === route)
