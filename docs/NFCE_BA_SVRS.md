# Coleta de XML original de NFC-e da Bahia

O Monitor Windows 1.4.0 inclui o coletor WebView2 para a página oficial de download. O aceite com o certificado do escritório permanece pendente. A base desta correção foi `e5d97c9` em `develop`, após a integração da fila e da correção de build macOS.

## Operação no escritório

1. Em configurações da empresa, abra o Monitor do estabelecimento baiano. A capacidade de coleta por chave é opcional em modo local. A instalação Windows informa sua versão, horário da comunicação e condições de uso do certificado e do armazenamento.
2. Na tela **NFC-e BA / SVRS**, use **Obter pelo Monitor**. Selecione chaves ou todos os pendentes do estabelecimento na competência e filtro atuais. A seleção fica gravada no servidor. Seleções de várias filiais geram lotes separados. O histórico permite pausar, retomar, cancelar, reatribuir e repetir itens com falha.
3. Acompanhe o motivo exibido na própria tela. Uma instalação compatível pode receber a demanda na fila. A reserva para aquisição depende também de transporte validado, certificado acessível, comunicação recente e espaço na estação.
4. O XML torna-se disponível após a conferência entre o protocolo correlacionado, o único arquivo recebido e os bytes do acervo. O operador com permissão de exportação pode baixar o XML daquele item, o manifesto ou a exportação em partes. O ZIP é opcional. As rotinas de escrituração continuam acessíveis pelos comandos fiscais do Escritura.

## Persistência e integridade

- O servidor materializa até 1.000 chaves explícitas ou 10.000 pendências filtradas por lote. As referências originadas de TXT, digitação e Receita passam pela validação no recorte da empresa, estabelecimento e competência. A tarefa pode atender a mais de um lote. Os controles de cada lote e seus resultados finais são independentes.
- A entrega padrão e a entrega `nfce_ba_svrs` têm protocolos independentes, inclusive quando os bytes e o vínculo são idênticos. O processamento SVRS grava o original documental. Somente o caminho padrão continua elegível para a política de autoescrituração do cliente. O Monitor legado continua usando o mesmo endpoint.
- A primeira entrega correlacionada exige os três cabeçalhos da tarefa, posse de uma reserva vigente e autorização. No servidor fica o resumo criptográfico do token de reserva. A resposta de um upload aceito pode ser recuperada com a mesma geração, bytes e vínculo. O servidor confere SHA-256, estrutura de `nfeProc`, emitente, modelo 65, ambiente de produção, competência, chave e protocolo autorizador. Os indicadores de XMLDSig e XSD permanecem falsos.
- Na estação, a fila SQLite registra cada consumidor do conteúdo. O uploader padrão lê somente suas próprias entregas. A reserva do portal pertence à estação, é renovável e impõe intervalo entre perfis. A coleta por chave e a renovação têm execução independente do ciclo de pastas, distribuição por NSU e Ciência de NF-e.
- O preparo de uma exportação congela o manifesto. O processo lê um original por vez, confere seu hash e grava as partes em disco com até 1.000 XMLs e 256 MiB descompactados. O acesso exige permissão de exportar em cada requisição. Pendências constam do manifesto com seu motivo. A disponibilidade das partes é de 24 horas.
- SQLite preserva os protocolos, bytes, filhos e índices anteriores ao reconstruir a restrição de unicidade. A troca é transacional e inclui verificação de integridade. A migração operacional 010 do PostgreSQL altera a restrição sem recriar a tabela de recepção. Leitura e restauração de backups usam as colunas da versão registrada no próprio backup.
- Para suspender novas aquisições, desabilite a capacidade na instalação. Os bytes pendentes e os recibos aceitos continuam guardados. O rollback operacional usa a versão do Monitor que conhece os dois consumidores. Antes de voltar a um binário anterior, drene ou preserve as filas e seus arquivos SQLite pelo processo de backup da instalação. Na atualização do Monitor, reinicie serviço e bandeja com a mesma versão.

## Provas reproduzíveis

Dados fiscais e credenciais das provas são sintéticos. Ambiente de execução Linux x86-64, Python 3.12, PostgreSQL 17.12, .NET SDK 10.0.404 e Chromium Headless 158.0.8127.0.

| Prova | Comando ou ponto de entrada | Evidência observada |
|---|---|---|
| Coleta em SQLite e PostgreSQL | `PYTHONPATH=.:tests python -m unittest -v tests.test_nfce_downloads` com `ESCRITURA_POSTGRES_TEST_DSN` | 20 testes aprovados. Inclui 1.000/1.001 chaves, 10.000/10.001 pendências, reserva concorrente, idempotência entre canais, revogação de acesso a ZIP já preparado, original alterado, migração com rollback e restauração de backup com dois protocolos. |
| Regressão fiscal e das integrações | `tests.test_nfstock`, `tests.test_nfstock_global_assisted_preview`, `tests.test_sync_agent`, `tests.test_integration_intake`, `tests.test_nfce_identity_contract`, `tests.test_nfce_identity_lookup`, `tests.test_reception_automation`, `tests.test_dfe_posting` mais os testes da coleta na rodada inicial | 117 testes aprovados na rodada com PostgreSQL. A rodada de 20 acima contém os cenários acrescentados depois. |
| Suíte operacional | `tests.test_postgres_operational`, `tests.test_sync_agent` e os casos da coleta disponíveis na rodada | 133 descobertos, 131 aprovados e 2 pulados. O teste de atualização do histórico e restauração do backup antigo passou após a correção da leitura versionada. |
| Driver e migração PostgreSQL | `tests.test_postgres_backend` e `tests.test_postgres_migration_stage` | 31 testes aprovados com instância descartável PostgreSQL 17. |
| Monitor e HTTPS | `dotnet run --project monitor/Tests` e `PYTHONPATH=.:tests python -m scripts.probes.monitor_https` | Canais locais nas duas ordens, quota, reinício, cabeçalhos e preservação até o recibo. Na prova HTTPS, um Monitor .NET entregou os bytes a um servidor Escritura local com PostgreSQL, e o SHA-256 do acervo coincidiu. Esse transporte é entre Monitor e Escritura. |
| Interface Windows | `dotnet build monitor/Desktop -p:EnableWindowsTargeting=true` | Compilação cruzada concluída com zero erros e zero avisos. Instalação e execução sob as contas Windows do escritório integram o aceite de campo. |
| Interface web | `npm ci` e `npm run build` em `frontend` e `node --test frontend/tests/*.test.js` na raiz | Build concluído e 253 testes JavaScript aprovados. |
| Coleta em navegador | `python -m scripts.probes.nfce_batch_browser`, com o frontend compilado | A interface criou um lote de 13 chaves em SQLite, mostrou a validação do transporte pendente, pausou, retomou e cancelou o lote. O ZIP baixado continha um manifesto de 13 cancelamentos e nenhum XML. Verificados desktop, celular e Escape. |
| Navegação | `python scripts/browser_workspace_context.py` e `python scripts/browser_workspace_tabs.py` | Conferências de F8, empresa, competência e alternância de abas executadas no Chromium. |
| Smoke geral de navegador | `python scripts/smoke_browser.py` | A tela fiscal e o bloqueio sem Monitor passaram. A rodada local do smoke geral parou na abertura do visualizador de PDF, em `browser_exports.py`, no Chromium Headless. O resultado do smoke geral permanece separado da prova específica de coleta. |

As contagens das suítes se sobrepõem. As capturas abaixo mostram o ambiente de teste em que o transporte está bloqueado. [Lote no desktop](evidencias/nfce-ba-svrs/lote-desktop.png) · [Lote no celular](evidencias/nfce-ba-svrs/lote-celular.png).

## Validação da SVRS na estação

O comando **Obter pelo Monitor** envia as chaves ao Monitor na bandeja da conta Windows autorizada. O servidor e o Monitor devem conter o protocolo de validação v1. A estação precisa do A1 selecionado e do Microsoft Edge WebView2 Runtime. Os serviços por NSU, Ciência e captura de pastas continuam no serviço Windows.

O Monitor navega ao [Download XML da SVRS](https://dfe-portal.svrs.rs.gov.br/NFCESSL/DownloadXMLDFe) em um perfil privado. Seleciona o certificado que corresponde ao certificado público do perfil e verifica os controles da página no momento da consulta. Usa o formulário, os cookies e os tokens entregues pelo próprio site. Uma mudança de controles ou de origem interrompe a consulta. Um desafio visível abre a janela para o operador. O Monitor recebe o arquivo concluído ou a resposta XML, valida o conteúdo e mantém os bytes originais.

Antes de reservar o lote, o servidor escolhe uma chave da mesma empresa e estabelecimento. Se há um XML válido no acervo da competência, compara seu SHA-256 com o recebido da SVRS. Na ausência de referência, exige duas leituras iguais da primeira chave pendente em sessões novas, respeitando o intervalo configurado. Essa segunda modalidade comprova repetibilidade. A comparação com o arquivo manual do escritório pode ser feita na guia **Atividade → Conferir XML de referência na SVRS**. O Monitor lê a chave do arquivo, refaz a consulta com o A1 e apresenta a comparação dos bytes. A conferência local também funciona antes da atualização do servidor.

A validação é ligada à instalação, ao certificado e à versão do fluxo. A troca de certificado exige nova comprovação. O backend confere empresa, estabelecimento, competência, autorização vigente e estrutura do original em cada prova. A amostra de validação não cria lançamento fiscal. Os arquivos do lote passam pelo canal documental `nfce_ba_svrs` e só ficam disponíveis após confirmação no acervo. O último comprovante local fica em `%LOCALAPPDATA%/Escriture/SVRS/<perfil>/ultima-coleta.json`, com a etapa alcançada, seleção do certificado, códigos de resposta e interrupção. No sucesso também registra tipo de entrega, tamanho e SHA-256 do XML. URLs com parâmetros, valores do formulário e cookies ficam fora do registro.

O teste Windows em `monitor/BrowserTests` usa um portal HTTPS de loopback, certificado de teste, cookie, campo antifalsificação e download de XML em WebView2. O acesso externo feito nesta revisão retornou HTTP 503 antes do formulário. A captura com o A1 e a comparação do XML real do escritório continuam pendentes até a execução na estação.

## Matriz de aceite

A tabela registra a matriz levantada na implementação inicial da fila. A evolução do transporte está descrita na seção anterior. “Parcial” significa que apenas os subcenários indicados têm evidência. “Estação” exige o Windows autorizado ou um retorno real do portal. A validação criptográfica opcional tem identificação própria.

| ID | Caso | Estado | Evidência ou pendência |
|---|---|---|---|
| K01 | Chave válida BA/65 de estabelecimento vinculado | Testado | Criação por chave e reserva no estabelecimento. |
| K02 | Tamanho/UF/modelo/mês/DV inválido | Testado | TXT inválido, competência, modelo e dígito. A seleção também revalida cada chave. |
| K03 | CNPJ alfanumérico no formato já suportado | Testado | CNPJs alfanuméricos nas empresas da suíte HTTP em ambos os bancos. |
| K04 | CNPJ de outra empresa/filial fora do vínculo | Testado | Chave de emitente alheio e contexto de empresa diferente recusados. |
| K05 | TXT com BOM, CRLF, delimitadores, espaços e repetidas | Testado | TXT com BOM, CRLF, delimitadores e repetição. |
| K06 | TXT maior que 1 MiB ou mais de cinquenta erros | Testado | Texto acima de 1 MiB e 60 erros com amostra de 50. |
| K07 | Meses/filiais diferentes no ingresso e na seleção | Parcial | Agrupamento de duas filiais em JS, limites do snapshot em ambos os bancos. Aceite multifilial na estação pendente. |
| K08 | Histórico de outro exercício | Parcial | Ano divergente e navegação F8 verificados em testes separados. |
| K09 | Chave RFB ou registro antigo | Parcial | Fonte compartilhada com a fila Receita e regressão da consulta. Lote de referências históricas do escritório pendente. |
| K10 | Falta de leitura/importação/exportação/configuração | Testado | Leitura da fila, importação e exportação revalidadas por rota, inclusive partes preparadas. |
| K11 | Monitor com token apenas assisted:ingest, capacidade/vínculo válidos | Testado | Token exclusivo de ingestão usado pelo Monitor nos testes HTTP. |
| K12 | Token com scopes ampliados ou instalação sem capacidade SVRS | Testado | Controle de capacidade e regressões do vínculo e escopos em test_sync_agent. |
| K13 | Permissão revogada entre criação, claim e upload | Testado | Revogação de importação e token entre reserva e upload. |
| K14 | Troca de empresa/ano/usuário com requisição em curso | Parcial | F8, abas e rejeição de empresa inativa testados. Corrida envolvendo troca de usuário ainda sem prova específica. |
| H01 | Upload legado sem os três headers | Testado | Upload padrão legado e prova HTTPS do Monitor .NET. |
| H02 | Upload com os três headers válidos | Testado | Recepção real nos dois bancos com os três cabeçalhos. |
| H03 | Um ou dois headers presentes | Testado | Remoção de cada cabeçalho produz 422. |
| H04 | Task-Id desconhecido/alheio ou primeira entrega com token/generation inválidos | Testado | Instalação alheia e prova de reserva inválida rejeitadas. |
| H05 | Lease vencido, devolvido ou reassumido por outra geração | Testado | Expiração, nova geração, rejeição da reserva anterior. |
| H06 | Cliente envia channel/origin/nome tentando escolher modo | Parcial | O canal da entrada vem da correlação no servidor. Sem prova específica de todas as combinações de parâmetros extras. |
| H07 | Recibo standard oferecido para concluir tarefa SVRS | Testado | Protocolo padrão rejeitado na tarefa SVRS. |
| H08 | client_enabled=true e canal nfce_ba_svrs | Testado | client_enabled ativo com regra válida, sem pendência do protocolo SVRS. |
| H09 | client_enabled=false e canal nfce_ba_svrs | Testado | Coleta com configuração inicial desligada e confirmação documental. |
| H10 | Reprocessar/repetir/reiniciar recebimento SVRS | Testado | Repetição, perda de resposta e reconciliação independente do cliente. |
| H11 | Standard com client_enabled=true | Testado | O protocolo padrão gera a pendência fiscal com a regra ativa. |
| H12 | Standard com client_enabled=false | Testado | Recepção padrão sem regra ativa nas regressões de recepção. |
| H13 | NF-Stock com nfstock_enabled configurado | Testado | Regressões de NF-Stock e escrituração de origens configuradas. |
| H14 | SVRS primeiro, captura standard posterior real, mesmos bytes e vínculo | Testado | SVRS antes da pasta no SQLite local e em ambas as bases do servidor. |
| H15 | Standard primeiro, inclusive concluído e data=NULL, SVRS depois | Testado | Pasta antes de SVRS, incluindo recuperação de BLOB liberado. |
| H16 | Duas entregas simultâneas, mesmo SHA, mesmo canal | Testado | Envios HTTP simultâneos do mesmo XML com o mesmo protocolo. |
| H17 | Duas entregas simultâneas, mesmo SHA, canais diferentes | Testado | Envios HTTP simultâneos resultam em protocolos distintos para os dois canais. |
| H18 | Resposta de upload aceito se perde e lease expira | Testado | Reenvio recupera o protocolo mesmo após desabilitação, sem criar terceira recepção. |
| M01 | Banco legado preenchido, sem coluna channel | Testado | Recepção e arquivo filho preservados na migração SQLite. Histórico real do PostgreSQL testado. |
| M02 | Nova UNIQUE com channel | Testado | Dois protocolos para o mesmo SHA em canais distintos, deduplicação no mesmo canal. |
| M03 | Tabelas filhas/FKs/histórico de intake e fila local | Testado | Filhos e referências, contagem e bytes restaurados. Reabertura do SQLite do Monitor. |
| M04 | Migração SQLite com FKs ativas | Testado | Rollback injetado, segunda execução e foreign_key_check no SQLite. |
| M05 | Migração PostgreSQL real | Testado | PostgreSQL 17.12 com schema histórico preenchido, upgrade e restauração. |
| M06 | Migração repetida ou reinício no meio | Testado | Falha durante a cópia SQLite e repetição da migração, histórico PostgreSQL reaplicável. |
| M07 | Backup/restauração com registros dos dois canais | Testado | Backup PostgreSQL com ambos os canais foi restaurado em schema separado e conferido por digest. |
| M08 | Versões antigas do Monitor e compatibilidade de atualização | Parcial | Caminho de arquivo legado e migração do Monitor testados. Instalador Windows com filas pendentes depende de campo. |
| C01 | A1 CurrentUser utilizável pelo operador | Estação | Confirmar thumbprint no CurrentUser e uso da chave pelo processo real. |
| C02 | Dois certificados, renovação ou nomes iguais | Estação | Validar renovação ou certificados de mesmo nome na instalação. |
| C03 | A1 ausente/expirado/chave privada inacessível | Parcial | Há diagnóstico sob a identidade do processo. Casos de ACL e A1 vencido aguardam Windows. |
| C04 | Serviço sob conta distinta do usuário | Estação | Comparar a conta configurada do serviço e o usuário da bandeja. |
| C05 | Modo local com backend Linux | Parcial | Servidor Linux e isolamento do controle documental exercitados. A autenticação do portal por Windows está pendente. |
| C06 | Redirecionamento/host inesperado | Estação | Restrição de hosts e redirecionamentos será testada no transporte observado. |
| C07 | Sessões de empresas/certificados diferentes | Estação | Comprovar isolamento da sessão autenticada do portal entre perfis. |
| P01 | Download já comprovado manualmente pelo usuário | Relato local | Download manual informado pelo operador. Captura técnica e SHA-256 da referência seguem pendentes. |
| P02 | Exigência de login, captcha, certificado ou confirmação | Estação | Reproduzir o pedido de autenticação ou interação que o portal efetivamente apresentar. |
| P03 | Layout, token ou contrato do portal mudou | Estação | Observar o contrato real antes de implementar o adaptador e suas respostas de mudança. |
| P04 | HTTP200 com HTML de login/erro | Parcial | Corpo HTML é rejeitado pelo validador de original. Resposta autenticada do portal pendente. |
| P05 | 429/503/Retry-After/timeout | Parcial | Intervalo e Retry-After testados por relatório de Monitor sintético. Limites reais do portal pendentes. |
| P06 | Consulta não encontra a nota | Parcial | Registro de ausência e repetição manual testados. Resposta de ausência da SVRS pendente. |
| X01 | Original nfeProc completo da chave solicitada | Testado | Fixture nfeProc aceita em produção lógica com SHA conferido até o ZIP. |
| X02 | retConsSitNFe, protNFe, resumo ou evento isolado | Testado | Resumo e resposta de consulta são rejeitados como original. |
| X03 | HTML/DANFE/JSON convertido em XML | Testado | HTML e JSON recusados. |
| X04 | Protocolo de outra chave/CNPJ/modelo/ambiente | Testado | Ambiente, modelo, protocolo e chave conferidos novamente no servidor. |
| X05 | XML malformado, DTD, entidade, profundidade/tamanho excessivo | Testado | DTD, XML malformado e profundidade inválida recusados, limites de estrutura e bytes ativos. |
| X06 | XML aceito estruturalmente sem verificador criptográfico | Testado | Contrato do resumo e do manifesto informa assinatura e XSD não verificados. |
| X07 | Raiz/Id/modelo corretos, bytes adulterados após armazenamento | Testado | Alteração do arquivo no acervo faz falhar a abertura individual do item. |
| X08 | XML autorizado e cancelamento recebido separadamente | Parcial | Regressões de identidade e cancelamento. Documento real com evento posterior pendente. |
| X09 | Cancelamento chega antes do XML | Parcial | Regressões de conciliação do histórico de cancelamento. UAT de evento anterior pendente. |
| X10 | Mesma chave com bytes diferentes | Testado | Duas versões de uma chave conservam ambos os hashes. O manifesto sinaliza a divergência, e o ZIP anterior continua vinculado aos bytes registrados. |
| X11 | XML/ZIP legado e exportação nova por partes | Parcial | ZIP em duas partes com limite reduzido, hash dos ZIPs e bytes originais conferidos. Teste de volume máximo de 256 MiB por parte pendente. |
| X12 | Metadados originais/emitente/competência/valores | Parcial | Emitente, competência, protocolo e metadados do acervo conferidos com fixture. |
| X13 | NFC-e submetida às rotinas de Ciência | Parcial | A fila por chave não dispara Ciência. Suíte de assinatura e envio do fluxo de NF-e existente passou. |
| X14 | Serviço RS NFC-e e demais DF-e existentes | Testado | Suíte do Monitor para distribuição DF-e, NFS-e e conservação de cursores. |
| Q01 | Clique duplo, all_pending e requisição repetida | Testado | Repetição, conflito, snapshot imutável e limites completos de 1.000/10.000. |
| Q02 | Concorrência de tarefas, perfis, serviço e tray | Parcial | Claim HTTP concorrente e dois coordenadores SQLite na estação. Serviço/tray Windows simultâneos pendentes. |
| Q03 | Monitor cai antes/depois de salvar ou restaurar original local | Testado | Fila local reaberta e original preservado até o recibo. |
| Q04 | Original obtido, upload indisponível e orçamento local no limite | Testado | Quota e espaço insuficiente impedem a gravação, preservando o estado anterior. |
| Q05 | Pausar/cancelar/repetir lote com tarefa compartilhada | Testado | Pause/cancel de lotes compartilhados e repetição somente dos itens escolhidos. |
| Q06 | Reatribuição e mudança de certificado/configuração | Parcial | A reatribuição de tarefa compartilhada é rejeitada. Troca de certificado de campo pendente. |
| Q07 | Atualização/rollback do Monitor com fila pendente | Parcial | Migração e reabertura local exercitadas. Instalação/rollback em Windows aguardam aceite. |
| Q08 | Instalação antiga sem capacidade nova | Testado | Instalação sem capacidade ou transporte confirmado não recebe uma reserva operacional. |
| U01 | Nova ação na view NfceBahiaView | Testado | Tela NFC-e BA, escolha do Monitor, lote de 13 chaves e paginação de consulta. |
| U02 | Offline, bloqueado, interação humana, quota ou erro | Parcial | Estação ausente e transporte pendente em Chromium. Interação/limite reais do provedor pendentes. |
| U03 | Troca de contexto e resposta tardia | Parcial | Provas do contexto F8 e abas. Resposta tardia durante logout não foi reproduzida na estação. |
| U04 | Tela estreita, teclado, foco e avisos | Testado | Desktop 1440, celular 390, Escape e ausência de transbordo horizontal. |
| U05 | Manual/TXT/Receita/NF-Stock/anexação/download/ZIP | Parcial | Digitação/TXT, NF-Stock, anexo e exportação nas regressões e no navegador. Smoke geral de PDF não concluído localmente. |
| U06 | Bloco opcional nfce_ba_svrs da política | Parcial | Política opcional, modo local/BA, interface e compilação do Monitor. Uso interativo em Windows pendente. |
| U07 | Logs/evidências | Parcial | Falhas normalizadas e detalhes de provedor omitidos no teste. Logs de captura do portal aguardam UAT. |
| U08 | Fluxo Windows real completo | Estação | Comparação manual, Monitor e acervo com A1 autorizado. |
| U09 | Prévia/confirmação fiscal do novo canal | Parcial | Canal SVRS não cria pendência com automação ligada. Regras existentes de fechamento e prévia testadas nas regressões fiscais. |
| O01 | Assinatura válida de fixture assinada específica | Opcional | XMLDSig, cadeia e XSD não foram implementados. Os indicadores do documento permanecem não verificados. |
| O02 | infNFe adulterado, Signature alterada ou ausente | Opcional | XMLDSig, cadeia e XSD não foram implementados. Os indicadores do documento permanecem não verificados. |
| O03 | ID duplicado e assinatura de outro nó | Opcional | XMLDSig, cadeia e XSD não foram implementados. Os indicadores do documento permanecem não verificados. |
| O04 | Certificado vencido hoje ou revogação indisponível | Opcional | XMLDSig, cadeia e XSD não foram implementados. Os indicadores do documento permanecem não verificados. |
| O05 | Documento persistido/download após verificação | Opcional | XMLDSig, cadeia e XSD não foram implementados. Os indicadores do documento permanecem não verificados. |
| A01 | Referência manual | Relato local | Download manual informado. Captura sanitizada e SHA-256 de referência pendentes. |
| A02 | Coleta integrada | Estação | Fila e 13 chaves testadas localmente. Falta a coleta autenticada em ambas as modalidades. |
| A03 | Automação fiscal já habilitada | Parcial | Regra fiscal válida com client_enabled foi testada. Falta repetir com XML real autorizado. |
| A04 | Colisão nas duas ordens | Parcial | As duas ordens e os respectivos recibos foram comprovados com os mesmos bytes sintéticos. |
| A05 | Perda de conexão/reinício | Parcial | Reinício, entrega perdida e geração testados. Repetição ponta a ponta na estação pendente. |
| A06 | Duas empresas | Parcial | Acesso entre empresas e revogação rejeitados. UAT com usuários efetivos pendente. |
| A07 | Interação humana/expiração | Estação | Reproduzir expiração e intervenção humana com o A1. |
| A08 | Cancelada/histórica | Estação | Validar uma nota histórica e uma com cancelamento conhecido, quando disponíveis. |
| A09 | Regressão operacional | Parcial | Regressões, manifesto, ZIP e revogação de exportação comprovados. Aceite operacional do escritório pendente. |
| A10 | Upgrade e conta do serviço | Estação | Upgrade de banco reproduzido. Falta instalador e conta Windows com A1. |
