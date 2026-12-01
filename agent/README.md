# Escritura Sync 0.6.0

O sincronizador usa o template Tauri desktop 1.2.0 fornecido pela Codisplan. A interface Vue administra um monitor Rust que mantém a fila local e entrega documentos ao Escritura por HTTPS.

O cadastro de empresas, o shell, a autenticação, o dashboard, as guias, a busca e os serviços nativos vêm do template. Em **Cadastros → Empresas**, use **Configurar** na linha da empresa ou **Configuração do sincronizador** na ficha. **Ferramentas → Sincronização** reúne arquivos, histórico, relatórios, prévia e apuração documental autorizada. O diagnóstico do monitor integra **Sistema → Diagnósticos**. Usuários, perfis e documentação da API continuam no menu. Os cadastros genéricos do template estão desabilitados nesta edição. A documentação do modelo permanece em [TEMPLATE_1.2.0.md](docs/TEMPLATE_1.2.0.md).

Os botões **Consultar CNPJ** e **Consultar IE** usam o cadastro local autorizado, alimentado pelo vínculo com a empresa do Escritura e pelos dados complementares do cadastro. Uma inscrição estadual ausente fica pendente.

Na atualização da 0.3.0, o agente importa os usuários legados e reaproveita a fila, as origens, os tokens, os documentos e os protocolos existentes. Após autenticar, a senha legada passa ao formato do núcleo. O banco SQLite local do agente é independente do PostgreSQL do servidor.

Consulte os protocolos da estação em **Fiscal → Monitor Fiscal**. Em **Instalações do sincronizador**, a última comunicação informa o número de arquivos pendentes, os erros e a pausa do monitor.

## Primeira instalação

No Escritura, **Ferramentas → Downloads** oferece os instaladores do Escritura Sync para Windows x64, macOS Apple Silicon, macOS Intel e Linux amd64. A sessão do Escritura dá acesso ao download. A imagem inclui os instaladores conferidos do Sync, e a aplicação os replica no MinIO configurado.

1. No Escritura, abra **Cadastros → Empresas → editar empresa → Sincronizador**. Identifique a instalação, selecione matriz ou estabelecimento e escolha se o cliente pode consultar a apuração documental. Clique em **Emitir token**. Copie o token e a URL indicada nessa aba.
2. Instale o EXE no Windows, copie o aplicativo do DMG para Aplicativos no macOS ou instale o DEB no Linux. Abra **Escritura Sync**, abra Primeiro acesso e defina a senha do usuário master que aparece na tela (por padrão, admin). Nas próximas aberturas, a tela inicial exige usuário e senha. Fechar para a bandeja bloqueia a sessão.
3. No **agente**, abra **Cadastros → Empresas**. Se o cadastro ainda não existir, salve a empresa com o CNPJ do estabelecimento selecionado no Escritura. Clique em **Configurar → Vínculo com o Escritura**. Informe a URL HTTPS e o token da instalação. **Verificar e avançar** confere o CNPJ com o servidor. **Concluir configuração** vincula esta instalação. O mesmo formulário permite substituir o token emitido no Escritura.
4. Na mesma ficha, **Pastas monitoradas** seleciona as pastas e subpastas e **Monitor e serviço** controla a inicialização, o intervalo de leitura e as extensões. Use `xml,txt,zip` para esses formatos ou `*` para todos. A conta do serviço precisa ter acesso às pastas escolhidas. A fila, os recibos e o vínculo existentes são reaproveitados na atualização.
5. Em **Sistema → Perfis de usuários**, escolha as permissões. Em **Usuários**, atribua o perfil e vincule os estabelecimentos. O menu do usuário permite encerrar a sessão. O monitor continua processando a fila com a sessão bloqueada.

| Plataforma | Serviço do sistema |
|---|---|
| Windows x64 | Serviço `EscrituraSync` no SCM. O Windows solicita elevação ao instalar e pede a conta com direito de logon como serviço. Para compartilhamentos, use um caminho UNC acessível a essa conta. O ZIP inclui `install-windows.ps1`. |
| macOS Intel e Apple Silicon | LaunchDaemon do launchd em `/Library/LaunchDaemons`. O aplicativo instalado em Aplicativos solicita autorização administrativa. O ZIP inclui `install-macos.sh`. |
| Linux amd64 | Unidade de usuário do systemd `escritura-sync.service` com linger para iniciar antes do login. O ZIP inclui `install-linux.sh`. |

O painel e o consumidor da fila têm travas independentes por perfil. Abrir o painel novamente restaura a janela existente. O serviço de boot tem prioridade sobre o monitor de sessão.

## Recepção por API ou webhook no cliente

Em **Empresas → Configurar → Origens e tokens**, habilite o canal, selecione a porta e emita um token para cada aplicação de origem. O receptor escuta em `127.0.0.1`, por padrão na porta 61001. Os tokens da API local, dos webhooks e do Escritura têm finalidades distintas. A API do Escritura continua acessível aos ERPs que enviam diretamente ao servidor.

| Operação local | Contrato |
|---|---|
| Enviar arquivo | `POST /v1/arquivos?filename=livro.txt` com o arquivo original no corpo e `Authorization: Bearer TOKEN_DA_ORIGEM`. Também aceita o nome no cabeçalho `X-File-Name`. |
| Receber webhook | `POST /webhooks/arquivos` aceita o mesmo corpo e nome. Aceita também JSON com `filename` e `content_base64` e o cabeçalho `Content-Type: application/json`. O webhook aceita Bearer ou `X-Webhook-Token`. |
| Consultar recibo | `GET /v1/recibos/{sha256}` ou `GET /webhooks/recibos/{sha256}`. A aplicação de origem recebe seu protocolo local, eventual erro e o protocolo do Escritura após entrega. |

Exemplo para uma aplicação que já tem seu token na variável de ambiente `SYNC_TOKEN`.

```sh
curl --fail-with-body -H "Authorization: Bearer ${SYNC_TOKEN}" \
  -H "X-File-Name: livro.txt" --data-binary @livro.txt \
  http://127.0.0.1:61001/v1/arquivos
```

O HTTP 202 local confirma a gravação dos bytes na fila. O HTTP 202 do Escritura confirma a guarda do arquivo no servidor e retorna protocolo, SHA-256, empresa e estabelecimento. O monitor exige correspondência desses campos antes de liberar a cópia de transporte. As origens permanecem registradas quando o mesmo conteúdo chega por mais de um caminho. O limite é de 8 MiB por arquivo enviado. O cliente deve repetir erros transitórios e respeitar a capacidade da fila.

## Relatórios e apuração local

**Documentos fiscais**, na página inicial e na visão fiscal da Sincronização, mostra arquivos validados, em revisão, com validação parcial ou pendentes. Selecione a competência e clique em um total para abrir a fila filtrada. A competência vem do XML ou do retorno de processamento do Escritura. Arquivos sem competência ficam na visão geral.

**Ferramentas → Sincronização → Arquivos e histórico** permite pesquisar arquivo, chave, hash e protocolo e consultar o motivo de uma revisão. A guia **Relatórios** resume arquivos distintos por mês de coleta, origem inicial, situação e volume, com impressão e exportação CSV.

Na guia **Prévia de arquivos**, escolha um arquivo local de até 8 MiB. A conferência lê o arquivo em memória, antes de qualquer coleta. Em uma instalação vinculada, a estrutura fica disponível também para empresas que usam somente o transporte de arquivos. Para XML, apresenta raiz, namespace, versão, grupos e elementos. Para SPED, conta os tipos de registro. Para ZIP, lista os membros e permite inspecionar os arquivos internos.

O acesso aos campos fiscais e ao XML original exige autorização documental vigente e vínculo do documento com o estabelecimento. Em **Arquivos e histórico → Detalhes**, a mesma prévia usa os bytes pendentes, o acervo autorizado ou os membros informados no recibo. Quando o original já foi liberado, a tela indica como conferir uma cópia local.

**Apuração documental** exige autorização da empresa no Escritura e sessão local. A visão consolida os totais declarados de CBS e IBS do estabelecimento por competência e direção. Valores ausentes aparecem sem valor declarado. O painel exclui dos totais cancelamentos confirmados, XMLs de teste e chaves com versões divergentes. A diferença matemática entre saídas e entradas exige cobertura completa dos valores considerados. A visualização HTML apresenta emitente, destinatário, chave, protocolo, itens disponíveis e XML original escapado. Os lançamentos e os retornos oficiais são conferidos no Escritura. O agente não consulta serviços fiscais.

O monitor renova a autorização a cada dois minutos quando há conexão. A consulta local expira em até quinze minutos sem renovação. A revogação confirmada elimina a cópia analítica local. Ao liberar a função, o monitor reexamina as pastas e consulta os originais já recebidos por esta instalação no Escritura, inclusive XMLs em ZIPs processados.

## Configurações existentes e empresas

O vínculo de transporte identifica uma instalação e um estabelecimento. As integrações REST do template pertencem à empresa da ficha. A atualização mantém IDs, tokens e logs. Quando há um vínculo anterior inequívoco, as integrações existentes recebem a empresa correspondente. Se a empresa estiver pendente, o usuário master pode associar cada integração e seu histórico na ficha correta em **Integrações externas**. O escopo é verificado nas operações de consulta, gravação, teste e exclusão. Os parâmetros que controlam o processo nativo desta instalação ficam na ficha do estabelecimento vinculado.

## Atualização e armazenamento

A versão 0.5.0 conserva o identificador do instalador e o perfil `EscrituraSync`. Para atualizar a partir das versões 0.1 ou 0.2, encerre o painel e o serviço antes de substituir o executável. Preserve o diretório de dados da conta. No primeiro acesso crie o administrador local. A fila e os protocolos anteriores permanecem nesse diretório. Atualize o receptor do Escritura para a versão desta PR antes de conectar o novo agente.

Em **Empresas → Configurar → Atualizações**, cadastre a chave pública do distribuidor conferindo a impressão digital por um canal independente. Selecione o executável e o manifesto assinados. O supervisor testa a nova versão e recupera a anterior se a inicialização falhar. A chave privada permanece com o distribuidor. O utilitário `packaging/sign-update.py` gera manifestos e assina os executáveis.

O SQLite local guarda a fila e os parâmetros no perfil da conta do sistema. O servidor Docker usa PostgreSQL. O diretório do perfil contém o token necessário ao serviço autônomo e deve ser acessível apenas à conta da instalação.

## Derivação e validação

| Código do template anexado | Aplicação no sincronizador |
|---|---|
| `template/template-app-tauri-desktop-1.2.0_default.zip` e `app.manifest.json` | Base original versionada, identidade da aplicação e derivação preservadas. SHA-256 do ZIP `a11bbcd352f8925618e355b77753039a1501b525d616d9b5f8953c588564ff52`. |
| `src/pages/LoginPage.vue`, shell, temas, guias, busca, splash, cartões e diálogos | Login adaptado ao primeiro administrador e aos perfis locais, preferências visuais por usuário, componentes ligados à fila e às permissões do Rust. |
| Bandeja, inicialização e serviços | Abertura única, bloqueio ao recolher a janela e supervisão do monitor pelo SCM, systemd ou launchd. |
| Recepção local e webhook | Configuração explícita de canais e porta no monitor. O domínio de sincronização acrescenta credenciais individuais, fila durável, recibos e escopo de origem. |

Em `agent/`, rode `npm ci && npm run build`, `python packaging/test-template.py` e `cargo test --locked --manifest-path src-tauri/Cargo.toml`. Em Linux, `python packaging/test-upgrade.py` testa assinatura, rollback e fila pendente. O teste integrado `scripts/probes/intake_agent_https.py` usa o servidor Escritura real com PostgreSQL descartável, certificado TLS de teste e documentos fictícios. O workflow de distribuição instala cada pacote no seu sistema operacional e exercita os processos nativos.
