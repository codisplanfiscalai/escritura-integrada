# Assistente integrado — revisão para develop

Esta revisão entrega infraestrutura e fluxos nativos testados, mas **não conclui o escopo integral acordado**. A [matriz por operação](native-inventory.md) e seu [JSON verificável](native-inventory.json) incluem rotas HTTP e WebSocket, roteadores aninhados e rotas fora do OpenAPI público. A existência da API manual não é contabilizada como integração pelo agente.

## Pacote integrado

O Core 0.4.0 vem no serviço OCI privado e no SDK `app/_assistant_vendor`, contrato 2.0, commit `2b5d993d18bfcf340ceaaa7ca1859cd19f4140bc` e SHA-256 agregado `798b6f691adb2b2d3baa99310a755bfda8fa3f541c30142f8377c541f01a3821`. O mesmo conteúdo é distribuído pelo PIGE360. O Compose normal inclui o Core por digest em `deploy/assistant-image.lock.json`, sem porta pública e com volumes exclusivos. O perfil desktop usa o mesmo SDK no processo. Não há servidor central, clone manual nem download de código/modelo a cada inicialização. Veja [IA-API.md](IA-API.md).

Os arquivos ficam no volume de dados nativo, subdiretório `assistant/`. O backend usa a sessão autenticada, empresa, matriz, módulo, competência e ambientes NF-e/NFS-e. Originais são cifrados, e conversas, aprovações, fila e resultados são privados por usuário/contexto. Uma tarefa não acompanha o usuário ao trocar de empresa ou competência. Uma instalação nova gera identidade e chave exclusivas.

O avatar móvel abre chat por OpenAI, com + anexos, prévia e aprovação exata, voz revisável e contexto ativo. Sistema → Assistente · IA configura modelo/chave e privacidade. A API fica desativada até configuração administrativa. Manuais versionados alimentam consulta documental com origem; isso não é treinamento. A configuração v1 explícita continua compatível.

## Execução comprovada e limites

O teste `tests/test_assistant_operator.py` parte de XML fictício anexado na conversa, separa arquivo inválido, analisa sem criar registros, prepara/aprova, chama o importador e a escrituração nativos, corrige o documento, revisa novamente e entrega PDF pelo modelo oficial `reference-entries-p1a-v1`. Repetir o comando não duplica o documento. A troca de empresa bloqueia o link privado anterior. Outro usuário da mesma empresa não lê a conversa, e um perfil sem direito de escrituração é negado.

O modelo do livro é o modelo de referência existente da aplicação, com suas limitações nativas visíveis. Não se afirma homologação legal do modelo nem cobertura de todas as categorias de livro. NF-e é o cenário completo demonstrado; NFC-e, CT-e e NFS-e dependem de ensaios adicionais por categoria. Não há emissão ou transmissão fiscal neste fluxo. Filiais são recusadas quando o vínculo diverge da matriz; o adaptador ainda não implementa o seletor completo de estabelecimentos. PDFs/imagens são evidências privadas; OCR fiscal e extração assistida desses formatos ainda faltam, e PDF não substitui XML.

Consultas fiscais, contábeis e financeiras são paginadas, respeitam o módulo e a competência. As demais rotinas de recepção/conectores, conciliação, apuração, fechamento, serviços e exportações continuam disponíveis manualmente; a matriz identifica as que ainda não possuem ferramenta do agente.

## Recuperação e operação

O backup SQLite nativo incorpora o histórico e originais privados. A restauração é isolada, mantém a identidade da instalação e remove autorizações de sessão; propostas exigem revisão e monitores ficam pausados. PostgreSQL transporta o pacote privado no backup e o recupera em diretório separado, indicado por `assistant_state_directory`; sua ativação consistente com o banco deve seguir o procedimento nativo. Não substituir diretórios de uma aplicação em execução.

Para atualizar, faça backup consistente pelo host, obtenha o pacote novo com antecedência e siga o fluxo normal. Para rollback, pare a aplicação, use a imagem/pacote anterior fixado e restaure banco e estado privado do mesmo ponto. O esquema privado 1 é verificado; incompatibilidade bloqueia o agente e não inicializa outro livro/ledger. O backup e o rollback PostgreSQL, o pacote offline completo e os binários Windows/macOS ainda precisam de homologação própria nesta revisão. Não se declara suporte a múltiplas réplicas. A indisponibilidade do SDK não deve impedir o uso manual.

Monitores são consultas limitadas e avisos privados, com pausa/silenciamento/encerramento; não corrigem nem transmitem nada. Sessão expirada exige retomada autenticada. Retenção automática, canais externos e monitoramento independente da sessão ainda faltam; exclusão explícita da conversa remove seus originais privados e preserva registros oficiais.

## Evidências anteriores e ordem

- Core: [PR #3](https://github.com/wkarts/ARGWS-Assistant-CORE/pull/3). CI da revisão anterior do Core [aprovado](https://github.com/wkarts/ARGWS-Assistant-CORE/actions/runs/46925709377), incluindo 37 testes, Chromium e Docker do Core.
- Integração: 4 cenários novos SQLite aprovados; O CI [confirmou os 3 cenários do operador aplicáveis ao PostgreSQL](https://github.com/codisplanfiscalai/escritura-integrada/actions/runs/46923134715/job/143610192408); o quarto valida exclusivamente o arquivo SQLite. Regressões de backup: 21 testes locais aprovados. Empacotamento Windows + novos fluxos: 14 aprovados, 4 PostgreSQL não executados localmente.
- Suíte ampla: 2.022 testes executados; 4 erros de socket Unix vedado neste ambiente e 239 testes não executados por requisitos de plataforma/serviços. Não se registra a suíte ampla como integralmente aprovada. CI preservado, sem excluir os testes.
- Build Vue aprovado. `scripts/qa_assistant_embedded.py` valida desktop/celular, chat, anexo, prévia e ESC e gera evidências sintéticas no CI. O painel integrado desktop/celular passou no [CI da revisão 938f328](https://github.com/codisplanfiscalai/escritura-integrada/actions/runs/46927161176/job/143625595370), com [capturas e resultado](https://github.com/codisplanfiscalai/escritura-integrada/actions/runs/46927161176/artifacts/15630739670). Chromium/Docker/PostgreSQL não foram executados localmente. O pacote atual acrescenta a validação tipada antes das consultas nativas e exige a conclusão do CI do próprio commit.

Ordem de incorporação proposta: Core #3 → esta atualização do Escriture e PIGE360 #148, cada qual com seu CI. Esta PR continua a #131 sobre develop; não realiza merge, deploy, cobrança, envio externo ou transmissão. Conclusão geral depende de satisfazer os itens faltantes da matriz e o aceite de instalação/recuperação de todos os perfis.

## Revisão de conversa por API — 2026-12-02

Core 0.4.0: 71 testes e smoke HTTP; [publicação estável aprovada](https://github.com/wkarts/ARGWS-Assistant-CORE/actions/runs/46994071816), incluindo Chromium desktop/móvel, Docker e promoção do mesmo digest para `0.4.0`, `main` e `latest`. O hospedeiro fixa o digest da [release 0.4.0](https://github.com/wkarts/ARGWS-Assistant-CORE/releases/tag/0.4.0), não um alias móvel. O SDK publicado tem SHA-256 `6ee756680467d7f9299bc5ef0fd3f24d0e05af7582a58e2ce2d12e3e98d96763`, conferido com `SHA256SUMS`, e revisão igual à imagem. Protocolo OpenAI controlado nos testes, sem consumo pago.

O pacote inclui o mesmo SHA/digest nos dois sistemas. `qa_assistant_package.py` valida serviço retirado do Compose normal, duas instalações, HMAC, indisponibilidade, recarga offline e persistência. O resultado desse teste no host depende de acesso de leitura ao pacote GHCR e deve ser conferido no CI deste commit. A release estável substitui a referência candidata que falhava com `manifest unknown`. Quando o pacote for privado, autorize o repositório consumidor no pacote ou configure o segredo `CORE_PACKAGES_TOKEN` com leitura. Não coloque esse token no produto.

As matrizes nativas continuam parciais. A revisão melhora a conversa e a distribuição; não transforma módulos faltantes em operações comprovadas. O backup nativo cobre estado do host; os volumes OCI precisam de cópia consistente própria, conforme IA-API.md. O Core foi integrado e publicado; não houve deploy da aplicação.
