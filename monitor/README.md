# Escriture Monitor

O Monitor recebe documentos de pastas e de ERPs, grava os bytes na fila SQLite da instalação e os entrega por HTTPS ao estabelecimento vinculado. Windows, Linux e macOS usam o mesmo coletor e o mesmo protocolo de recibos. O painel Windows usa WPF. A integração NF-Stock do portal continua disponível como fonte independente.

## Instalação no Windows

No portal Escriture, abra **Downloads → Escriture Monitor → Baixar Monitor para esta instalação**. Extraia o ZIP completo e execute o instalador como administrador. Confira a origem HTTPS apresentada durante a instalação. O EXE avulso usa `https://escriture.codisplan.com.br`.

Escolha a identidade que acessará os certificados e as pastas antes do login.

| Opção do instalador | Certificado A1 | Pastas de captura |
| --- | --- | --- |
| Conta Windows da empresa | Pessoal do usuário escolhido | Permissões dessa conta. Informe o caminho UNC para compartilhamentos. |
| Conta própria do serviço | Pessoal do Computador Local | Conceda leitura das pastas e da chave privada ao serviço `NT SERVICE\EscritureMonitor`. |

O serviço **EscritureMonitor** inicia com o Windows. Após o login do operador, o ícone da bandeja oferece **Abrir**, **Pausar/Retomar coleta**, **Verificar atualizações** e **Sair da bandeja**. Fechar a janela a recolhe. A fila fica em `%ProgramData%\EscritureMonitorData`. No primeiro uso com a conta anterior, o Monitor importa os vínculos e as filas daquela conta. Ao mudar para a conta própria do serviço, confira os A1 também no repositório do computador.

A instalação em uso conserva a conta do serviço em reparos e atualizações. O Windows verifica versões ao iniciar e diariamente às 03h, no horário do computador. O atualizador confere a assinatura da distribuição e o SHA-256 do instalador antes de aplicá-lo. O instalador aguarda o encerramento do serviço e da bandeja, troca os arquivos e reinicia o serviço. A origem de atualização pertence à instalação. Para uma nova versão ser oferecida, publique um pacote com versão superior em `monitor/Desktop/Escriture.Monitor.csproj`. Preserve a chave `monitor-distribution-key.pem` no volume persistente do servidor ao migrar a instalação.

1. No Escriture, em **Empresas → Editar empresa → Monitor Escriture**, abra **Nova instalação**, identifique a matriz ou filial, configure a coleta e emita o token. Para uma instalação existente, use **Configurar** na mesma linha. O ID e os recibos continuam associados ao estabelecimento.
2. No monitor, a URL HTTPS vem preenchida. Você pode editá-la ao criar o vínculo. Informe o token apresentado. Cadastre as pastas da empresa, uma por linha, e clique em **Validar vínculo e salvar**. Repita em **Nova instalação** para cada estabelecimento.
3. A captura de pastas inclui XML e arquivos compactados com XML. Os documentos ficam na fila mesmo sem conexão. O recibo do Escriture distingue envio, conclusão, revisão e processamento parcial. Os originais permanecem nas pastas.
4. Na aba Monitor Escriture do portal, selecione os serviços fiscais e confira a UF do estabelecimento. No computador, selecione o certificado disponível para a identidade escolhida no instalador. Se a empresa indicou pastas no portal, valide o vínculo e confirme os caminhos no computador. O monitor usa a chave do certificado nesse computador. Os documentos são encaminhados pelo token vinculado à empresa. Reserve um computador coletor por estabelecimento e serviço para compartilhar a sequência fiscal.
5. A Ciência da Emissão (210210) vem marcada por instalação. Você pode desligá-la. Atua sobre resumos elegíveis recebidos diretamente na distribuição nacional de NF-e. O envio de XML de pasta não gera manifestações. O protocolo fica na fila para o Escriture. Se a transmissão ficar sem retorno, consulte o evento antes de qualquer nova operação. A distribuição pode entregar o XML completo em uma consulta posterior.
6. Se a coleta fiscal for feita no servidor, selecione **No servidor** e confira os parâmetros da empresa em **Recepção fiscal**. Essa modalidade acompanha a automação existente de NF-e e NFS-e nacional com o A1 cadastrado na empresa. A automação de ciência do monitor atua na consulta local. CT-e e serviços estaduais usam o computador. O modo servidor permite continuar enviando XMLs das pastas.

A rota adicional GET `/integrations/v1/monitor/fiscal` informa a agenda da empresa ao monitor. Publique a alteração do backend junto com o cliente para habilitar as consultas. O token da instalação permanece protegido pela DPAPI do Windows, com escopo da conta ou do computador conforme a identidade do serviço e acesso ao diretório de dados por ACL.

## Transição do Escritura Sync

A troca usa o mesmo token da instalação e o mesmo estabelecimento do portal. Você pode concluir a fila no Sync antes da troca ou recuperar o banco local. Para recuperar a fila:

1. Pause a captura e encerre o processo do Sync. No Monitor, valide o vínculo existente com o mesmo token. Se precisar renová-lo, renove na mesma instalação.
2. Em **Fila → Importar fila do Sync**, selecione o arquivo `fila.db` da estação. No cliente de terminal, use `escriture-monitor importar-fila ID /caminho/fila.db`. A importação confere servidor, empresa, estabelecimento, instalação e SHA-256 de cada arquivo pendente.
3. Confira as quantidades de pendências, recibos e origens. Os recibos já emitidos continuam consultáveis. Os itens em revisão permanecem na base original. Guarde essa base também para consultar seu histórico analítico.
4. Confirme as pastas e a porta usada pelo ERP. Se o Sync usava outra porta, informe-a em **Integrações locais** ou em `escriture-monitor porta NUMERO`. A API reaproveita as credenciais ativas importadas. Inicie a coleta no Monitor.

## Linux e macOS

Os artefatos da release incluem o `.deb` para Linux amd64 e os `.pkg` para macOS Intel e Apple Silicon. A imagem do portal distribui os dois instaladores Windows. No Linux e macOS a operação é por terminal. Use a conta que tem acesso às pastas e, quando aplicável, à chave privada do A1.

```sh
escriture-monitor vincular https://escriture.exemplo.br /caminho/dos/xml
escriture-monitor listar
escriture-monitor fila ID
escriture-monitor executar
```

O vínculo pede o token na entrada. Use `escriture-monitor certificados` e `escriture-monitor certificado ID IMPRESSAO_DIGITAL` para selecionar um A1 disponível à conta. Após validar em primeiro plano, encerre o processo e execute `sudo escriture-monitor-servico instalar CONTA` para iniciar no boot via systemd ou launchd. A conta deve usar o diretório padrão de dados para o serviço. A remoção do supervisor com `sudo escriture-monitor-servico remover` preserva os dados. No macOS, a coleta com A1 requer que o processo da conta consiga acessar a chave mesmo fora da sessão gráfica.

## API local para ERPs

Em **Integrações locais**, selecione a instalação e emita uma credencial para cada origem e canal. No terminal use `escriture-monitor emitir-origem ID api NOME`, substituindo o canal por `webhook` ou `websocket` conforme necessário. A chave aparece somente na emissão. A recepção escuta em `127.0.0.1:61001` quando existe uma origem ativa.

| Canal | Rota | Conteúdo |
| --- | --- | --- |
| API | `POST /v1/arquivos?filename=nota.xml` | Bytes originais do XML e `Authorization: Bearer TOKEN` |
| Webhook | `POST /webhooks/arquivos` | JSON com `filename` e `content_base64`, ou bytes com `X-File-Name`. Aceita Bearer ou `X-Webhook-Token` |
| WebSocket | `/v1/arquivos/ws` | Bearer na abertura e um envelope JSON por mensagem de texto |
| Recibo | `GET /v1/recibos/SHA256` ou `GET /webhooks/recibos/SHA256` | Use o token da origem que enviou o conteúdo |

O aceite local retorna `202` e um `protocolo_local`. O campo `protocolo_escritura` é preenchido depois que o servidor aceita o arquivo. A consulta do recibo permite acompanhar a conclusão. O limite é de 8 MiB por arquivo e a fila local recusa novas cargas de ERP acima de 512 MiB de pendências. Uma repetição com o mesmo conteúdo recupera o protocolo. A revogação tem efeito também nas conexões WebSocket já abertas.

## Compilação e validação

Com o SDK .NET 10, execute a partir da raiz do repositório.

```powershell
dotnet run --project monitor/Tests
dotnet publish monitor/Desktop/Escriture.Monitor.csproj -c Release -r win-x64 --self-contained true -o build/monitor-win64
python monitor/Installer/build.py build/monitor-win64 build/Escriture-Monitor-Windows-x64.exe
```

O empacotamento requer NSIS 3 no PATH. Os testes locais usam certificados fictícios e serviços fiscais simulados. O projeto de teste aceita `--https <origem> <xml>` e a variável `MONITOR_TEST_TOKEN` para verificar o recebimento em uma instância de teste do Escriture.

Na instalação interativa inicial, informe o token emitido em **Empresas → Editar empresa → Monitor Escriture** e confirme o nome e o CNPJ antes do início do serviço. Na primeira sessão da conta responsável, a bandeja abre o painel para escolher o A1 e conferir as pastas. A UF e o código IBGE vêm do cadastro da matriz ou da filial vinculada. Correções da UF no cadastro são consideradas na próxima consulta.
