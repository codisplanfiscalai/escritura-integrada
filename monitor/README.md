# Escriture Monitor para Windows

O monitor é um aplicativo próprio em C# e WPF. A pasta `monitor/` contém o cliente, a fila SQLite e o instalador. A integração NF-Stock do portal continua disponível como fonte independente.

## Instalação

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

Conclua os envios pendentes no cliente antigo antes de desinstalá-lo da estação. O Monitor usa sua própria fila SQLite. Para arquivos pendentes, também é possível colocar os XMLs originais em uma pasta de captura do Monitor. O portal mantém os tokens existentes, os estabelecimentos e os recibos. O instalador do Monitor atualiza as instalações anteriores do próprio Monitor. A partir da versão 1.2.0 o serviço lê a configuração fiscal do portal a cada ciclo autenticado.

## Compilação e validação

Com o SDK .NET 10, execute a partir da raiz do repositório.

```powershell
dotnet run --project monitor/Tests
dotnet publish monitor/Desktop/Escriture.Monitor.csproj -c Release -r win-x64 --self-contained true -o build/monitor-win64
python monitor/Installer/build.py build/monitor-win64 build/Escriture-Monitor-Windows-x64.exe
```

O empacotamento requer NSIS 3 no PATH. Os testes locais usam certificados fictícios e serviços fiscais simulados. O projeto de teste aceita `--https <origem> <xml>` e a variável `MONITOR_TEST_TOKEN` para verificar o recebimento em uma instância de teste do Escriture.

Na instalação interativa inicial, informe o token emitido em **Empresas → Editar empresa → Monitor Escriture** e confirme o nome e o CNPJ antes do início do serviço. Na primeira sessão da conta responsável, a bandeja abre o painel para escolher o A1 e conferir as pastas. A UF e o código IBGE vêm do cadastro da matriz ou da filial vinculada. Correções da UF no cadastro são consideradas na próxima consulta.
