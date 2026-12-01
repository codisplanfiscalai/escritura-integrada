# Monitor de documentos Escriture para Windows

O monitor é um aplicativo próprio em C# e WPF. A pasta `monitor/` contém o cliente, a fila SQLite e o instalador. A integração NF-Stock do portal e o sincronizador Tauri podem operar em paralelo.

## Instalação

Execute o instalador Windows x64 e abra **Monitor Escriture** no menu Iniciar. Ele instala o runtime no diretório do produto e cria um atalho de inicialização na sessão do usuário. Minimizar a janela mantém o monitor ativo. Fechar a janela encerra a coleta.

1. No Escriture, em **Empresas → Sincronizador**, emita uma credencial para o estabelecimento. Use uma credencial própria para o monitor.
2. No monitor, informe a URL HTTPS do Escriture e o token apresentado. Cadastre as pastas da empresa, uma por linha, e clique em **Validar vínculo e salvar**. Repita em **Nova instalação** para cada estabelecimento.
3. A captura de pastas inclui XML e arquivos compactados com XML. Os documentos ficam na fila mesmo sem conexão. O recibo do Escriture distingue envio, conclusão, revisão e processamento parcial. Os originais permanecem nas pastas.
4. Para consulta fiscal local, selecione os serviços, a UF e o certificado instalado no repositório pessoal do usuário do Windows. O monitor usa a chave do certificado nesse computador. Os documentos são encaminhados pelo token vinculado à empresa. Reserve um computador coletor por estabelecimento e serviço para compartilhar a sequência fiscal.
5. A Ciência da Emissão (210210) vem marcada por instalação. Você pode desligá-la. Atua sobre resumos elegíveis recebidos diretamente na distribuição nacional de NF-e. O envio de XML de pasta não gera manifestações. O protocolo fica na fila para o Escriture. Se a transmissão ficar sem retorno, consulte o evento antes de qualquer nova operação. A distribuição pode entregar o XML completo em uma consulta posterior.
6. Se a coleta fiscal for feita no servidor, selecione **No servidor** e confira os parâmetros da empresa em **Recepção fiscal**. Essa modalidade acompanha a automação existente de NF-e e NFS-e nacional com o A1 cadastrado na empresa. A automação de ciência do monitor atua na consulta local. CT-e e serviços estaduais usam o computador. O modo servidor permite continuar enviando XMLs das pastas.

A rota adicional GET `/integrations/v1/sync/monitor/fiscal` informa a agenda da empresa ao monitor. Publique a alteração do backend junto com o cliente para habilitar as consultas. O token da instalação permanece protegido pela DPAPI do usuário do Windows.

## Compilação e validação

Com o SDK .NET 10, execute a partir da raiz do repositório.

```powershell
dotnet run --project monitor/Tests
dotnet publish monitor/Desktop/Escriture.Monitor.csproj -c Release -r win-x64 --self-contained true -o build/monitor-win64
python monitor/Installer/build.py build/monitor-win64 build/Escriture-Monitor-Windows-x64.exe
```

O empacotamento requer NSIS 3 no PATH. Os testes locais usam certificados fictícios e serviços fiscais simulados. O projeto de teste aceita `--https <origem> <xml>` e a variável `MONITOR_TEST_TOKEN` para verificar o recebimento em uma instância de teste do Escriture.
