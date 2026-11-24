# Escritura Sync

Aplicação separada do Escritura. Um supervisor nativo inicia o processo Rust que lê as pastas e envia XML por HTTPS. A janela Tauri permite parear o computador, escolher pastas e consultar a fila. Fechar a janela mantém a bandeja. O serviço usa o perfil da conta que fez o pareamento.

## Instalação e pareamento

1. Instale o NSIS no Windows, copie o aplicativo do DMG para Aplicativos no macOS ou instale o DEB no Linux. Os pacotes de ensaio são artefatos do workflow **Instaladores do Escritura Sync**.
2. No Escritura, em Integrações, emita uma credencial exclusiva com escopo `assisted:ingest` para o CNPJ atendido. Informe no agente a URL HTTPS, o ID interno da empresa, o CNPJ completo, o ambiente e as pastas. Ao salvar, o servidor confirma o vínculo. Para outro CNPJ use uma instalação/perfil distinto. Ao expirar ou revogar a credencial, informe a substituta para o mesmo destino.
3. Ative o serviço da plataforma com os scripts da pasta `packaging`. A conta precisa ler cada pasta, inclusive compartilhamentos de rede. O monitor percorre os XMLs diretamente em cada pasta selecionada. Cadastre também as subpastas necessárias.

| Plataforma | Ativação após instalar |
|---|---|
| Windows | Execute `install-windows.ps1 -Executable 'caminho completo do escritura-sync.exe'` como administrador e informe a conta do pareamento. Ela precisa de logon como serviço. Para rede, prefira caminho UNC acessível à conta. |
| macOS | Instale em `/Applications/Escritura Sync.app` e execute `sudo ./install-macos.sh` na conta pareada. O LaunchDaemon executa com essa identidade. Confirme as permissões de privacidade para as pastas escolhidas. |
| Linux | Execute `./install-linux.sh` na conta pareada. A unidade systemd do usuário usa linger para iniciar após o boot. O administrador pode precisar habilitar linger para essa conta. |

O SQLite do agente fica no diretório de dados local da conta em `EscrituraSync/fila.db`. A fila mantém os bytes até validar HTTP 202, protocolo, SHA-256, CNPJ, empresa e ambiente. O original permanece na pasta de origem. A fila contém material fiscal e a credencial da instalação. Restrinja o acesso ao perfil do usuário, especialmente em máquinas compartilhadas. Uma instalação atende a um único destino. A perda do recibo causa reenvio idempotente. O agente só inicia conexões de saída. Em uma rede com autoridade certificadora privada, configure `ESCRITURA_SYNC_CA_FILE` com o PEM da autoridade nas contas do painel e do serviço.

## Atualização

O instalador permite cadastrar uma vez a chave pública do distribuidor no painel **Chave pública de atualização**. Selecione um arquivo de texto com os 32 bytes da chave pública Ed25519 em base64 e informe o SHA-256 hexadecimal dos 32 bytes, confirmado diretamente com o distribuidor por outro canal. Na linha de comando use `escritura-sync --trust-update-key distribuidor.pub SHA256`. O agente recusa uma troca de chave por esse comando e preserva o vínculo nas atualizações. Para distribuir instaladores já vinculados à sua chave, defina a variável de repositório `ESCRITURA_AGENT_UPDATE_PUBLIC_KEY` com os 32 bytes públicos Ed25519 em base64 antes de compilar. A chave privada de assinatura permanece sob controle do distribuidor. A assinatura é obrigatória e a atualização só fica disponível após o vínculo com a chave do distribuidor. Compile o executável para a mesma plataforma e gere um JSON UTF-8 com os campos `version`, `platform` (por exemplo `windows-x86_64`, `macos-aarch64`, `linux-x86_64`) e `sha256`. Assine seus bytes com Ed25519 e entregue o executável e o envelope JSON com `manifest` (esse JSON como string exata) e `signature` (assinatura em base64).

Na estação privada do distribuidor com Python 3.11+ e `cryptography`, os comandos abaixo geram a chave cifrada e assinam o executável nativo da próxima versão. Entregue a cada cliente `distribuidor.pub` e confirme a impressão digital por um canal independente. Guarde `assinatura.pem` com o distribuidor. Envie o executável e o manifesto assinado ao operador do agente.

```sh
python packaging/sign-update.py gerar-chave assinatura-escritorio
python packaging/sign-update.py assinar escritura-sync.exe --plataforma windows-x86_64 --versao 0.1.1 --chave assinatura-escritorio/assinatura.pem --saida manifesto.json
```

Use **Instalar atualização assinada** no painel ou `escritura-sync --update EXECUTAVEL ENVELOPE.json`. O supervisor mantém a instalação anterior, verifica assinatura, plataforma, versão e digest e executa o teste de saúde. Se o novo worker encerrar, o supervisor volta ao anterior. O visualizador abre a versão selecionada no próximo início. Esse mecanismo cobre atualizações do executável compatíveis com as bibliotecas já instaladas. Para trocar o próprio supervisor ou dependências do sistema, distribua novo instalador. O ensaio de rollback usa uma chave efêmera e XML sintético.

## Compilar e verificar

Na pasta `agent`, execute `cargo test --locked`. Para o aplicativo completo, use os pré-requisitos Tauri 2 da plataforma e `npx --yes @tauri-apps/cli@2.9.6 build --features desktop -- --locked`. Para o teste de atualização em Linux, use Python com cryptography e execute `python packaging/test-upgrade.py`. A CLI também oferece `--pair` (JSON por stdin), `--health`, `--status` e `--service`. Os scripts de instalação são entregues junto aos binários. O teste `--health` abre a base e valida a configuração legível. Ele não certifica o boot ou a interface gráfica.
