# Aceite do sincronizador do Escritura

A PR #93 reúne a aplicação 0.4.0 derivada do ZIP integral do template Tauri 1.2.0, o cadastro da instalação por empresa, a recepção por protocolo e a autorização da apuração local. A base `develop` desta revisão já contém as PRs #90, #91 e #94, incluindo a escrituração de serviços e o armazenamento PostgreSQL da Apuração Assistida. A recepção integrada complementa os módulos delas com os lotes e regras da revisão `fc16b93`. A instalação e os contratos operacionais estão no [manual do agente](../agent/README.md).

| Cenário | Verificação executável |
|---|---|
| Login obrigatório, perfil de consulta, empresa e apuração opcional | `agent/src-tauri/src/sync/client_tests.rs` e `tests/test_sync_agent.py` |
| Emissão, rotação e revogação preservando protocolos, isolamento e competências | `tests/test_sync_agent.py` e `tests/test_integration_intake.py`, incluindo PostgreSQL |
| Documento coletado por pasta e API, SPED por API, arquivo desconhecido por webhook, queda e retomada | `scripts/probes/intake_agent_https.py` |
| Perda do recibo, evento fora de ordem, recibos e duplicidade | Testes Rust da fila e testes do receptor fiscal |
| Instalação, painel único, janela fechada, reinício do worker e serviço nativo | `agent/packaging/probe-installed.py`, `probe-instance.py` e sondas de serviço do sistema |
| Recuperação do banco local após encerrar uma gravação à força | `agent/packaging/probe-installed.py` interrompe uma transação com alterações em 60 registros, reabre o núcleo e compara todos os valores confirmados antes da queda. O cenário roda na PR e nos pacotes nativos. |
| Atualização válida, assinatura ou impressão digital incorreta, falha da nova versão e rollback com XML pendente | `agent/packaging/test-upgrade.py` |
| Ficha da empresa, navegação e prévia | `agent/packaging/probe-company-workspace.py` abre a interface compilada em Chromium com IPC Tauri simulado. Percorre o vínculo, verifica o bloqueio no segundo estabelecimento, consulta as origens, abre o XML e testa os atalhos antigos. As imagens ficam no artefato **Cadastro-do-Sincronizador**. |
| Inspeção e isolamento nativos | Os testes Rust de `inspection.rs`, `external_api.rs` e `client_tests.rs` exercitam o leitor real, ZIP, registros SPED, XML malformado, expiração de autorização, persistência das credenciais existentes e acesso por empresa. |
| Interface do template, navegador e compilação Vue | `agent/packaging/test-template.py`, build do agente e build do Escritura |

Os ensaios usam arquivos fictícios, um escritório de teste e banco descartável. O recebimento e a publicação interna no Escritura disponibilizam os arquivos para conferência e escrituração. A apuração local usa documentos do cliente. O servidor mantém as visões **Documentos e Fisco** e **Escriturado**, inclusive a situação sem retorno oficial.
