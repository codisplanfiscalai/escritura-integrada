# Assistente integrado — revisão para develop

Esta revisão entrega infraestrutura e fluxos nativos testados, mas **não conclui o escopo integral acordado**. A [matriz por operação](native-inventory.md) e seu [JSON verificável](native-inventory.json) incluem rotas HTTP e WebSocket, roteadores aninhados e rotas fora do OpenAPI público. A existência da API manual não é contabilizada como integração pelo agente.

## Pacote integrado

O Core 0.3.0 vem em `app/_assistant_vendor`, com contrato 2.0, commit `82a95072150ebab5b1f97900793048f252284f56` e SHA-256 agregado `54a81e309c9e7e4e62dd536fe023be3f8c4a35840fd3a24f9fc613253e70343d`. É o mesmo conteúdo distribuído pelo PIGE360. A imagem Docker e os pacotes PyInstaller incluem Python, interface e trava de integridade; não baixam o Core na inicialização. Use o Compose e o procedimento normal do Escriture, sem serviço adicional, porta externa, conta de registro adicional ou variável de ambiente do agente.

Os arquivos ficam no volume de dados nativo, subdiretório `assistant/`. O backend usa a sessão autenticada, empresa, matriz, módulo, competência e ambientes NF-e/NFS-e. Originais são cifrados, e conversas, aprovações, fila e resultados são privados por usuário/contexto. Uma tarefa não acompanha o usuário ao trocar de empresa ou competência. Uma instalação nova gera identidade e chave exclusivas.

O painel abre na interface da empresa ativa e aceita anexos em lote, análise, revisão de campos, aprovação, consulta da fila e download privado. O perfil local sugere operações por regras determinísticas; não é um modelo de linguagem geral. A configuração legada explícita da #131 continua compatível; sem essa configuração, o painel integrado é o padrão.

## Execução comprovada e limites

O teste `tests/test_assistant_operator.py` parte de XML fictício anexado na conversa, separa arquivo inválido, analisa sem criar registros, prepara/aprova, chama o importador e a escrituração nativos, corrige o documento, revisa novamente e entrega PDF pelo modelo oficial `reference-entries-p1a-v1`. Repetir o comando não duplica o documento. A troca de empresa bloqueia o link privado anterior. Outro usuário da mesma empresa não lê a conversa, e um perfil sem direito de escrituração é negado.

O modelo do livro é o modelo de referência existente da aplicação, com suas limitações nativas visíveis. Não se afirma homologação legal do modelo nem cobertura de todas as categorias de livro. NF-e é o cenário completo demonstrado; NFC-e, CT-e e NFS-e dependem de ensaios adicionais por categoria. Não há emissão ou transmissão fiscal neste fluxo. Filiais são recusadas quando o vínculo diverge da matriz; o adaptador ainda não implementa o seletor completo de estabelecimentos. PDFs/imagens são evidências privadas; OCR fiscal e extração assistida desses formatos ainda faltam, e PDF não substitui XML.

Consultas fiscais, contábeis e financeiras são paginadas, respeitam o módulo e a competência. As demais rotinas de recepção/conectores, conciliação, apuração, fechamento, serviços e exportações continuam disponíveis manualmente; a matriz identifica as que ainda não possuem ferramenta do agente.

## Recuperação e operação

O backup SQLite nativo incorpora o histórico e originais privados. A restauração é isolada, mantém a identidade da instalação e remove autorizações de sessão; propostas exigem revisão e monitores ficam pausados. PostgreSQL transporta o pacote privado no backup e o recupera em diretório separado, indicado por `assistant_state_directory`; sua ativação consistente com o banco deve seguir o procedimento nativo. Não substituir diretórios de uma aplicação em execução.

Para atualizar, faça backup consistente pelo host, obtenha o pacote novo com antecedência e siga o fluxo normal. Para rollback, pare a aplicação, use a imagem/pacote anterior fixado e restaure banco e estado privado do mesmo ponto. O esquema privado 1 é verificado; incompatibilidade bloqueia o agente e não inicializa outro livro/ledger. O backup e o rollback PostgreSQL, o pacote offline completo e os binários Windows/macOS ainda precisam de homologação própria nesta revisão. Não se declara suporte a múltiplas réplicas. A indisponibilidade do SDK não deve impedir o uso manual.

Monitores são consultas limitadas e avisos privados, com pausa/silenciamento/encerramento; não corrigem nem transmitem nada. Sessão expirada exige retomada autenticada. Retenção automática, canais externos e monitoramento independente da sessão ainda faltam; exclusão explícita da conversa remove seus originais privados e preserva registros oficiais.

## Evidências e ordem

- Core: [PR #2](https://github.com/wkarts/ARGWS-Assistant-CORE/pull/2). CI da revisão anterior do Core [aprovado](https://github.com/wkarts/ARGWS-Assistant-CORE/actions/runs/46925709377), incluindo 37 testes, Chromium e Docker do Core.
- Integração: 4 cenários novos SQLite aprovados; O CI [confirmou os 3 cenários do operador aplicáveis ao PostgreSQL](https://github.com/codisplanfiscalai/escritura-integrada/actions/runs/46923134715/job/143610192408); o quarto valida exclusivamente o arquivo SQLite. Regressões de backup: 21 testes locais aprovados. Empacotamento Windows + novos fluxos: 14 aprovados, 4 PostgreSQL não executados localmente.
- Suíte ampla: 2.022 testes executados; 4 erros de socket Unix vedado neste ambiente e 239 testes não executados por requisitos de plataforma/serviços. Não se registra a suíte ampla como integralmente aprovada. CI preservado, sem excluir os testes.
- Build Vue aprovado. `scripts/qa_assistant_embedded.py` valida desktop/celular, chat, anexo, prévia e ESC e gera evidências sintéticas no CI. O painel integrado desktop/celular passou no [CI da revisão 938f328](https://github.com/codisplanfiscalai/escritura-integrada/actions/runs/46927161176/job/143625595370), com [capturas e resultado](https://github.com/codisplanfiscalai/escritura-integrada/actions/runs/46927161176/artifacts/15630739670). Chromium/Docker/PostgreSQL não foram executados localmente. O pacote atual acrescenta a validação tipada antes das consultas nativas e exige a conclusão do CI do próprio commit.

Ordem de incorporação proposta: Core #2 → esta atualização do Escriture e PIGE360 #148, cada qual com seu CI. Esta PR continua a #131 sobre develop; não realiza merge, deploy, cobrança, envio externo ou transmissão. Conclusão geral depende de satisfazer os itens faltantes da matriz e o aceite de instalação/recuperação de todos os perfis.
