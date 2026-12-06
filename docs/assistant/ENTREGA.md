# Assistente integrado — revisão de operação por pedido

Esta revisão corrige os bloqueios observados na conversa e amplia o catálogo para **60 ferramentas explícitas**. A [matriz atual por ferramenta](capabilities.md), com [JSON e hashes das evidências](capabilities.json), diferencia fluxos comprovados de projeções parciais. O [inventário de rotas nativas](native-inventory.md) registra a cobertura restante; uma consulta não conclui todo o módulo.

## Competência, empresa e privacidade

O avatar acompanha a competência sugerida da aplicação ou mostra competência livre no exercício ativo. O mês interno da sessão deixa de substituir essa preferência. Um pedido pode indicar outra empresa autorizada, outra competência ou intervalo de até 60 meses, inclusive entre anos, sem mudar a navegação manual. Empresa, estabelecimento, ambientes, competências e efeitos aparecem na prévia. Nomes ambíguos são recusados; não há retorno silencioso à empresa ativa.

Trocar a preferência de mês fecha a conversa anterior e abre o histórico privado correspondente ao reabrir o avatar. Usuário, empresa, sessão e permissões são revalidados na consulta, prévia, aprovação, fila, transação e download. Resultados de outro destino permanecem privados na conversa que os solicitou; links também revalidam o destino. O registro oficial segue as ACLs nativas.

A leitura de resultados pelo serviço de IA é autorizada uma vez por conversa, com revogação, e depende da configuração administrativa da instalação. Mudança nessa configuração invalida o consentimento anterior. Originais não são enviados. Aprovar leitura não autoriza escrita; cada gravação exige a versão exata da prévia. A IA permanece opcional e desativada em instalações novas.

## Fluxos executados e limites

- Anexo XML → análise privada → prévia → aprovação → importação/escrituração → correção/revisão → livro fiscal nativo, com idempotência e links privados.
- Acervo já sincronizado por NF-Stock/ERP/Agente → consulta por empresa/intervalo → classificação nativa → separação de duplicados e pendências → prévia sem criar importação → aprovação → escrituração dos aptos. Não exige reenviar o XML ou informar UUID interno.
- Centros de custo: criar e corrigir; contabilidade: criar lançamento e estornar; financeiro: criar título e registrar baixa; quatro módulos: fechar e reabrir competências. Cada comando tem permissão e efeito separados. Não há pagamento bancário, emissão, transmissão fiscal ou comunicação externa implícita.
- Projeções nativas explícitas cobrem cadastros, contabilidade, financeiro, fiscal, Auditor e períodos. Projeções ensaiadas com base vazia são marcadas parciais; não representam cobertura funcional total.

Os livros são os modelos de referência **existentes** `reference-entries-p1a-v1` e `reference-outputs-p2a-v1`, com limitações nativas. O cenário completo validado usa NF-e e livro de entradas. NFC-e, CT-e, NFS-e, livro de saídas e demais categorias exigem evidência própria. Livro de período com estabelecimentos misturados é recusado quando esta integração não consegue aplicar o filtro oficial. PDF/imagem é evidência; OCR fiscal ainda não está implementado e não substitui XML. Rotinas fiscais especializadas, SPED, conciliação completa, automações e demais comandos sem ferramenta permanecem lacunas.

## Distribuição integrada

Dependência desta atualização: **Assistant Core 0.7.1**. `app/_assistant_vendor/core.lock.json` registra a revisão exata e a integridade por arquivo; `deploy/assistant-image.lock.json` fixa a imagem de referência dos testes e do pacote offline. O Compose online usa `ASSISTANT_CORE_IMAGE` no `.env`, com `latest` como padrão e `pull_policy: always`. O SDK foi empacotado a partir do código exato aprovado no Core, com hashes conferidos. Consulte [CONVERSA-CONTEXTO.md](CONVERSA-CONTEXTO.md) para as melhorias do chat. Protocolo de transporte 1.0 e manifesto 2.0 continuam compatíveis. O Compose normal distribui o Core, sem porta pública, com estado e credenciais exclusivos por instalação; desktop usa o SDK empacotado. Não há download de código ou modelo na inicialização. O PIGE360 recebe sua atualização coordenada em PR própria; não se presume que atualizar o Core altera automaticamente outro hospedeiro.

O avatar é móvel, responsivo, com anexos, prévia e voz revisável. Uma falha de carregamento após atualização informa a necessidade de recarregar e não descarta edição manual automaticamente. Veja [IA-API.md](IA-API.md) e [operações por pedido](OPERACAO-POR-PEDIDO.md).

## Evidências da integração anterior

As evidências abaixo referem-se à integração por pedido já entregue. Os testes desta atualização de chat são registrados na sua PR e em CONVERSA-CONTEXTO.md.

Core: [PR #6](https://github.com/wkarts/ARGWS-Assistant-CORE/pull/6), [CI do commit entregue](https://github.com/wkarts/ARGWS-Assistant-CORE/actions/runs/47516259320) e [release publicada](https://github.com/wkarts/ARGWS-Assistant-CORE/releases/tag/0.5.0-dev.8.g109485f353fb). Foram aprovados 74 testes Python e Chromium desktop/móvel, incluindo consentimento, revogação e mudança de configuração.

Escriture: 35 testes locais aprovados em integração do operador, operações, Core, recepção e distribuição. Os 21 testes PostgreSQL destas classes não foram executados localmente por falta do serviço; o workflow exige PostgreSQL real, inclusive os novos cenários. Build Vue e `scripts/qa_assistant_embedded.py` aprovados em desktop/celular, com seleção livre/fixa, conversas distintas por competência, chat, anexo, análise, prévia e ESC. O protocolo do provedor foi controlado; serviços nativos e banco são reais descartáveis, sem consumo pago ou dados reais. O CI do próprio commit entregue precisa aprovar também pacote OCI, PostgreSQL e regressões amplas.

Base preservada: develop `0967defd88f4ecd1a919a0812ac87b19e416495f`. Esta correção incorpora a release publicada do Core sobre os commits já integrados; não reaplica a PR #131. A PR #145 já foi incorporada e suas alterações são preservadas.

## Operação e pendências de aceite

Backup SQLite nativo incorpora histórico e originais privados; restauração isolada não retoma autorizações ou automações. PostgreSQL transporta o pacote privado no backup com ativação consistente documentada. Volumes OCI requerem cópia consistente própria, conforme IA-API.md. Rollback exige pacote anterior e restauração do banco/estado privado do mesmo ponto. Não substituir diretórios em uso.

Não se declara múltiplas réplicas. Retenção automática, canais externos, monitores independentes da sessão, homologação completa de rollback/recuperação PostgreSQL, binários Windows/macOS e cobertura de todas as operações continuam pendentes. A indisponibilidade do Core não deve impedir os fluxos manuais. Esta entrega **não é aceite de 100% do escopo geral** nem prova de atualização da instalação em produção.
