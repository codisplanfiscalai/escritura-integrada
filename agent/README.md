# Escritura Sync

O Escritura Sync 0.2 usa o template desktop Tauri 1.2.0 entregue pela Codisplan. O painel Vue se comunica com o processo Rust no próprio computador. Os envios de XML e as consultas de protocolo saem por HTTPS para a API do Escritura.

## Instalação e pareamento

1. No Windows, execute o instalador NSIS. No macOS, arraste o aplicativo do DMG para Aplicativos. No Linux, instale o DEB. Ao atualizar uma instalação **0.1.0**, feche o painel antigo e pare o serviço antigo antes de substituir o executável. Preserve o diretório de dados da conta.
2. No Escritura, emita uma credencial individual com escopo `assisted:ingest` para o estabelecimento. Em **Pareamento**, informe a URL HTTPS, o código interno da empresa, a credencial e o ambiente. O CNPJ exibido na conferência vem da API. Autorize as pastas locais ou de rede e conclua. O agente conserva uma única vinculação por perfil. Para trocar uma credencial vencida, abra o mesmo pareamento.
3. O painel inicia o monitor automaticamente. Fechar a janela a recolhe para a bandeja. **Fechar painel** encerra a interface e preserva a sincronização. Um segundo clique restaura a janela existente. **Sincronizar ao entrar no computador** ativa a inicialização por sessão e pode ser ajustado em Diagnóstico. Para continuar desde o boot, inclusive antes do login, instale o serviço nativo da tabela na conta que fez o pareamento.

| Plataforma | Ativação após instalar |
|---|---|
| Windows | Execute `install-windows.ps1 -Executable 'caminho completo do escritura-sync.exe'` como administrador e informe a conta do pareamento. Ela precisa de logon como serviço. Para rede, prefira caminho UNC acessível à conta. |
| macOS | Instale em `/Applications/Escritura Sync.app` e execute `sudo sh install-macos.sh` na conta pareada. O LaunchDaemon executa com essa identidade. Confirme as permissões de privacidade para as pastas escolhidas. |
| Linux | Execute `sh install-linux.sh` na conta pareada. A unidade systemd do usuário usa linger para iniciar após o boot. O administrador pode precisar habilitar linger para essa conta. |

O SQLite do agente fica no diretório de dados local da conta em `EscrituraSync/fila.db`. A fila mantém os bytes até validar HTTP 202, protocolo, SHA-256, CNPJ, empresa e ambiente. O original permanece na pasta de origem. A fila contém material fiscal e a credencial da instalação. Restrinja o acesso ao perfil do usuário, especialmente em máquinas compartilhadas. Uma instalação atende a um único destino. A perda do recibo causa reenvio idempotente. O agente só inicia conexões de saída. Em uma rede com autoridade certificadora privada, configure `ESCRITURA_SYNC_CA_FILE` com o PEM da autoridade nas contas do painel e do serviço.

## Atualização

Em **Atualizações → Chave pública do distribuidor**, cadastre uma vez a chave pública do escritório. Selecione um arquivo de texto com os 32 bytes da chave pública Ed25519 em base64 e informe o SHA-256 hexadecimal dos 32 bytes, confirmado diretamente com o distribuidor por outro canal. Na linha de comando use `escritura-sync --trust-update-key distribuidor.pub SHA256`. O agente recusa uma troca de chave por esse comando e preserva o vínculo nas atualizações. Para distribuir instaladores já vinculados à sua chave, defina a variável de repositório `ESCRITURA_AGENT_UPDATE_PUBLIC_KEY` com os 32 bytes públicos Ed25519 em base64 antes de compilar. A chave privada de assinatura permanece sob controle do distribuidor. A assinatura é obrigatória e a atualização só fica disponível após o vínculo com a chave do distribuidor. Compile o executável para a mesma plataforma e gere um JSON UTF-8 com os campos `version`, `platform` (por exemplo `windows-x86_64`, `macos-aarch64`, `linux-x86_64`) e `sha256`. Assine seus bytes com Ed25519 e entregue o executável e o envelope JSON com `manifest` (esse JSON como string exata) e `signature` (assinatura em base64).

Na estação privada do distribuidor com Python 3.11+ e `cryptography`, os comandos abaixo geram a chave cifrada e assinam o executável nativo da próxima versão. Entregue a cada cliente `distribuidor.pub` e confirme a impressão digital por um canal independente. Guarde `assinatura.pem` com o distribuidor. Envie o executável e o manifesto assinado ao operador do agente.

```sh
python packaging/sign-update.py gerar-chave assinatura-escritorio
python packaging/sign-update.py assinar escritura-sync.exe --plataforma windows-x86_64 --versao 0.1.1 --chave assinatura-escritorio/assinatura.pem --saida manifesto.json
```

Use **Instalar atualização assinada** no painel ou `escritura-sync --update EXECUTAVEL ENVELOPE.json`. O supervisor mantém a instalação anterior, verifica assinatura, plataforma, versão e digest e executa o teste de saúde. Se o novo worker encerrar, o supervisor volta ao anterior. O visualizador abre a versão selecionada no próximo início. Esse mecanismo cobre atualizações do executável compatíveis com as bibliotecas já instaladas. Para trocar o próprio supervisor ou dependências do sistema, distribua novo instalador. O ensaio de rollback usa uma chave efêmera e XML sintético.

## Operação e integração

- **Visão geral** exibe recibos, pendências e revisões. **Fila e histórico** permite buscar nome, chave, hash e protocolo, ver motivo e reagendar uma tentativa. A resposta ao POST confirma recebimento. A consulta subsequente do protocolo fornece a situação no Escritura.
- **Pastas monitoradas** mostra arquivos encontrados, novos e erros de acesso. A opção de subpastas é individual da instalação. A varredura lê arquivos estáveis e mantém um índice de tamanho, modificação e hash. Um mesmo conteúdo em duas pastas gera uma única entrada. XML e cancelamento com conteúdos diferentes geram entradas independentes. Quando o documento chega depois, o agente antecipa a consulta do evento vinculado à mesma chave.
- A fila grava os bytes antes de enviar. Ao receber um 202, o agente confere protocolo, ambiente, empresa, CNPJ e hash. Depois grava o recibo e libera a cópia temporária na mesma transação. O original permanece no caminho autorizado. Uma falha de rede agenda reenvio. Um 429 respeita `Retry-After`. Erros de credencial suspendem o envio. Os documentos desconhecidos seguem para análise do receptor.
- O agente usa o contrato `GET /integrations/v1/companies/{id}/batches/binding`, `POST /integrations/v1/companies/{id}/batches` e `GET /integrations/v1/companies/{id}/batches/{protocolo}`. A integração em desenvolvimento está na revisão `fc16b93b508e44afcffe9df7a4f31779264cb6d1` da recepção. A validação da PR usa o receptor da própria revisão quando disponível e essa revisão de referência quando necessário. A escrituração, a apuração e os retornos oficiais pertencem ao servidor.

## Construção e testes

Na pasta `agent/`, execute:

```sh
npm ci
npm run build
python packaging/test-template.py
cargo test --locked --manifest-path src-tauri/Cargo.toml
npx --yes @tauri-apps/cli@2.9.6 build --features desktop -- --locked
```

No Linux, `python packaging/test-upgrade.py` testa atualização assinada e recuperação da versão anterior com arquivo pendente. Requer Python 3.11+ e cryptography. A prova gráfica aceita o caminho do executável instalado em `python packaging/probe-instance.py CAMINHO`. O workflow nativo instala cada pacote, abre o painel e testa a concorrência e o serviço da plataforma. O workflow de PR executa testes de contrato e de integração com PostgreSQL descartável. O empacotamento é reservado a `main` ou a uma entrega explícita de homologação.

## Origem do código

| Parte do template 1.2.0 | Aplicação no agente |
|---|---|
| ZIP e manifesto | O arquivo original está em `template/`. O gerador `scripts/create-derived-app.mjs` do modelo foi executado com `app.manifest.json`. A árvore ativa mantém `src/` para Vue, `src-tauri/` para Rust e o identificador anterior do instalador. |
| Shell Vue e tema | Layout, menu lateral, guias persistentes, busca, temas, densidade, editor de cores, splash, diálogos e componentes de dashboard são do anexo. As rotas e o estado operacional foram ligados à fila Rust. `test-template.py` compara componentes diretamente com o ZIP. |
| Bandeja e serviços | Eventos de janela, restauração, ícone de bandeja e ações seguem o modelo. O sincronizador completa o esqueleto de serviço Windows com SCM, adapta a unidade systemd e acrescenta launchd. Travas do sistema operacional coordenam painel, supervisor e consumidor da fila. |
| Módulos de demonstração | Vendas, cadastros genéricos, licenciamento, servidor HTTP de entrada, webhooks e telas fictícias ficam exclusivamente no arquivo original. |
