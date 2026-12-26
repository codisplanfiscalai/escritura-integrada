# NF-Stock: sincronização documental

Em **Integrações → NF-Stock**, o administrador configura uma única conta do escritório: Código CRM da Alterdata, token, habilitação e cadência. A [Alterdata](https://ajuda.alterdata.com.br/icoe/token-de-integracao-do-nf-stock-316277487.html) informa que o token é gerado uma vez na conta e é reutilizável para seus clientes. Ele fica no cofre, nunca é devolvido pela API e não precisa ser repetido por empresa.

Use F8 para escolher a empresa, revise os CNPJs e **salve o vínculo**. O formulário novo vem pré-ativado e com os estabelecimentos da própria empresa selecionados se o padrão global estiver ligado. A configuração global exige revisão e confirmação de cada vínculo, inclusive para empresas que já coletavam com credencial local. Em uma empresa vinculada, mantenha apenas os CNPJs disponíveis na conta NF-Stock. Use **Testar conexão** para verificar o acesso separadamente por CNPJ. Empresa já integrada ao mesmo CRM conserva o NSU e o histórico por estabelecimento. Um CRM anterior diferente fica pausado até vinculação explícita; seus registros legados são preservados.

Cadência global: manual, 10, 15 ou 30 minutos, 1, 6 ou 24 horas (padrão 1 hora). É diferente do timeout HTTP de 10 segundos por requisição. As sincronizações solicitadas continuam em segundo plano, inclusive quando a cadência é manual. O conector limita a 80 chamadas na janela móvel de 60 segundos por conta no banco compartilhado (a [Alterdata](https://ajuda.alterdata.com.br/nfstockbase/nf-stock-integracao-api-nf-stock) informa 90 por minuto) e respeita o `Retry-After` em 429 para todos os CNPJs da conta. A pausa global não apaga credenciais ou cursores; a desativação por empresa pausa apenas o vínculo daquela empresa.

Em **Integrações → NF-Stock → Sincronização**, escolha **Todo o acervo da empresa** e clique em **Sincronizar todo o acervo**. Para cada CNPJ vinculado, o Escritura consulta o histórico desde o NSU zero, inclusive quando uma coleta anterior já confirmou um NSU mais alto. A cobertura corresponde aos documentos que a conta disponibiliza para aquele estabelecimento. Em **Novidades desde o último NSU**, a consulta parte do último número confirmado. A cadência configurada usa esse mesmo ponto de partida.

O serviço de leitura da Alterdata se chama **MS-Exportação**. O Escritura obtém o XML fornecido pela API ou pelo link do documento e grava o original na recepção. A aba **Acervo de XMLs** mostra os arquivos à medida que chegam. Permite pesquisar por chave, CNPJ, competência ou nome e baixar um XML individual. O operador encontra os documentos elegíveis em **Importações fiscais → NF-Stock** para conferência e escrituração. A escrituração automática segue os parâmetros da empresa. [Documentação oficial do NF-Stock](https://docs-nfstock.pack.alterdata.com.br/)

A sincronização percorre todas as páginas, inclusive para lotes acima de 1.000 documentos. Cada página gravada tem um ponto de retomada. Após conferir a contagem e os NSUs do lote, o Escritura confirma o maior NSU. Falhas de download e divergências aparecem no andamento por estabelecimento. O reprocessamento reaproveita os mesmos bytes já arquivados.

### Buscar por período ou faixa de NSU

Em **Período de emissão**, informe o estabelecimento e as datas inicial e final. O intervalo pode atravessar vários exercícios. **Ano do exercício** preenche as datas do ano corrente da empresa. Clique em **Sincronizar intervalo**. O Escritura percorre NF-e, NFC-e, CT-e e NFS-e em janelas consecutivas de até 90 dias e grava os XMLs na mesma recepção. Para CT-e e NFS-e, também consulta o original do evento de cancelamento quando a listagem fornece sua referência.

Em **Intervalo de NSU**, informe o primeiro e o último número. Cada NSU é consultado individualmente e a tela informa os que o provedor devolveu como ausentes. A busca histórica continua após fechar a tela. Se a conta atingir o limite de consultas, o sistema aguarda e retoma da referência pendente. Depois de corrigir uma falha, use **Retomar busca**. **Cancelar busca** interrompe as próximas consultas. Os XMLs já recebidos ficam no acervo. Buscas sobrepostas reutilizam a fila de recepção e preservam o cursor da sincronização contínua.

Quando a sincronização termina, **Exportar período (.zip)** salva no computador os originais daquela execução. Os pacotes anteriores ficam em **Histórico → XMLs de períodos sincronizados**. O download é transmitido em blocos e admite ZIP64. A lista de cada execução aponta para os originais já arquivados. Repetir um download usa o acervo local. A permissão exigida é **Importações fiscais → Exportar**.

### Fila de NFC-e da Bahia

Abra **Fiscal → NFC-e BA / SVRS**. Digite as chaves, importe um TXT ou use **Buscar na Receita** para solicitar uma consulta de débitos da CBS com a credencial da empresa. Cada referência oficial recebida aparece na competência correspondente. O mês na tela filtra o acervo local. A cobertura remota segue os períodos disponibilizados pela Receita. [Consulta de débitos da CBS](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/novembro/receita-federal-libera-acesso-as-novas-apis-de-apuracao-da-cbs/)

O TXT aceita uma chave por linha e separadores de vírgula ou ponto e vírgula. A fila valida UF, modelo, dígito verificador, emitente e exercício. As chaves se agrupam por competência, e cada linha inválida tem um motivo. Com o NF-Stock habilitado e permissão de integração, selecione as chaves pendentes e use **Obter XMLs pelo NF-Stock**. Para obter um original no serviço **Download XML** da SVRS, abra o portal, autentique-se e anexe o XML da chave. Um XML já arquivado pode ser baixado individualmente ou em ZIP com até dez chaves da página. [Portal oficial da NFC-e](https://dfe-portal.svrs.rs.gov.br/Nfce)


## Atualização e retorno

Preserve o diretório de chaves do cofre e seu backup junto da configuração operacional. Não há DDL novo: a conexão global usa `meta`, e vínculos/cursor continuam no armazenamento operacional existente. Antes de mudar o CRM ou habilitar a cadência mais curta, salve os parâmetros, teste um CNPJ por vez e confira o último NSU e a próxima coleta. Ao voltar código anterior, ele não usa a credencial global. Pause a integração e confira quais empresas tinham credenciais locais válidas; não presuma que as empresas novas voltem a coletar ou que desativações feitas depois da migração sejam aplicadas por versões antigas.

## Documento auxiliar na Conferência

Abra o detalhe e escolha **Visualizar documento**. A prévia usa o leitor PDF interno e o XML fiscal completo da mesma empresa e ambiente, mesmo sem escrituração. Suporta DANFE (NF-e 55), DANFC-e (65), DANFSe (NFS-e Padrão Nacional) e DACTE (CT-e 57 no perfil validado pelo leitor). Para uma mesma chave, a prévia dá prioridade ao XML completo da recepção oficial e conserva as demais vias no histórico. Eventos e resumos sem o XML integral continuam sem PDF fiscal. Exige acesso e exportação da Apuração; abrir ou fechar o PDF não altera documento fiscal, filtragem ou contabilização.
