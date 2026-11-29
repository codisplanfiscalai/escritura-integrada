# Revisão de navegação, integrações e downloads

## Mudanças na operação

| Área | Como usar |
| --- | --- |
| Navegação | No desktop, o botão na borda do menu alterna entre a lateral completa e a barra de ícones. Cada ícone abre os itens autorizados do grupo. Esc fecha o grupo e devolve o foco. O navegador guarda a preferência por usuário. No celular, o botão no cabeçalho abre o menu. |
| Cadastros, importações e relatórios | Onze entradas que reutilizam componentes exibem o nome da rotina aberta no menu. Auditoria carrega somente o histórico da empresa. Classificações fiscais consulta seu catálogo. Os indicadores de regras aparecem na parametrização fiscal. |
| NF-Stock | A guia Sincronização mostra a conta efetiva, a situação, o agendamento e o último NSU confirmado. Pendências reúne os protocolos para revisão. Histórico lista as execuções. Os parâmetros do escritório ficam no cabeçalho. Nos parâmetros da empresa é possível usar outra credencial, ajustar o intervalo, selecionar os CNPJs e pausar a coleta. |
| Apuração assistida | Os filtros do período podem ser recolhidos. O resumo mantém o recorte visível. A pesquisa da Conferência aguarda a pausa na digitação e a atualização periódica pausa durante a leitura do documento selecionado. |
| Sync 0.5.1 | Na fila do estabelecimento, os totais por situação abrem o respectivo filtro. Os arquivos retidos aparecem em revisão. O painel acompanha as mudanças da fila. O retorno de uma consulta iniciada no vínculo anterior é descartado ao trocar de empresa. |
| Downloads | A lista oferece a versão atual e a anterior disponível do Sync por plataforma. Em **Armazenamento e histórico**, o administrador confere produto, versão, quantidade de cópias, espaço ocupado e espaço removível. A ação **Aplicar retenção** confirma os candidatos e registra quem executou, as versões e os bytes removidos. |

## Retenção dos instaladores

O publicador percorre as páginas do prefixo `distribution/` no MinIO configurado para a instalação. Para reconhecer um instalador, confere a estrutura do caminho, o produto, o nome produzido pelo empacotador, o tamanho e o SHA-256 registrado pelo publicador. Em buckets versionados, considera as versões físicas, inclusive cópias antigas sob a mesma chave.

Ao iniciar uma imagem com catálogo, confirma a publicação dos instaladores atuais antes de aplicar a retenção. Uma recompilação da mesma versão e plataforma reutiliza a cópia já publicada. A ordem das versões é semântica. Para o Sync, ficam a atual e a anterior existente. Os instaladores históricos do sistema principal que saíram do catálogo passam a ser removíveis. Uma imagem em rollback ou um catálogo incompleto bloqueiam a limpeza. Os arquivos fiscais e os objetos fora do padrão de distribuição ficam fora da seleção.

O espaço recuperável da instalação aparece na auditoria. O tamanho total de um bucket também pode incluir XMLs e outros arquivos.

## Verificações reproduzíveis

- **Telas web** — executar o build em `frontend`, iniciar `python scripts/run_preview.py --port 8765` com diretório de demonstração descartável e rodar `python scripts/browser_view_inventory.py`. O relatório JSON identifica a entrada do menu, o título e a largura excedente em 1440 e 390 px. Nesta revisão, 55 entradas autorizadas abriram nas duas larguras. O teste também cobre a navegação por teclado, persistência após recarregar e os diálogos do NF-Stock.
- **Apuração e Sync** — `scripts/browser_assisted_v2.py` cobre as sete guias e os cenários fictícios de conferência. O ensaio Chromium do Sync cobre cadastro, vínculo, fontes, XML e diagnóstico. O build do agente executa a checagem de tipos do Vue. Os dez testes do processo de distribuição passaram, incluindo a atualização da versão usada na identidade do painel, no manifesto da aplicação e na configuração mobile.
- **NF-Stock** — as suítes `test_nfstock` e `test_nfstock_global_assisted_preview` exercitam os vínculos do escritório e as exceções por empresa, cursor por CRM/CNPJ, pausa compartilhada indicada pela API e recepção. O teste de carga usa mais de mil documentos sintéticos. As variantes de PostgreSQL usam `ESCRITURA_POSTGRES_TEST_DSN`.
- **Instaladores** — `tests/test_installers.py` exercita seleção e ordem das versões, catálogo autenticado e retenção. O cenário com MinIO usa um bucket descartável versionado, duas cópias de um instalador retirado, um XML fictício e um arquivo com nome desconhecido.
- **Inventário do código** — 162 componentes Vue tiveram seus templates analisados. A verificação de sintaxe percorreu 495 arquivos Python, 105 arquivos JavaScript e 22 scripts de shell. Foram identificadas 5.399 definições de funções Python. A cobertura funcional vem dos cenários das suítes e dos percursos de navegação. A contagem do código não mede cobertura de ramos.

## Prévias com dados fictícios

[Menu expandido](evidencias/revisao-navegacao/menu-expandido.webp) · [Menu recolhido](evidencias/revisao-navegacao/menu-recolhido.webp) · [NF-Stock no celular](evidencias/revisao-navegacao/nfstock-celular.webp) · [Conferência fiscal](evidencias/revisao-navegacao/apuracao.webp) · [Painel do Sync](evidencias/revisao-navegacao/sync.webp)
