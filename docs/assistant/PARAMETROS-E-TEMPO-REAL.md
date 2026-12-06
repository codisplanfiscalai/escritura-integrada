# Assistente: parâmetros, resultados e tempo real

O pacote usa o SDK 0.8.0 do Core. A revisão e a integridade estão em `app/_assistant_vendor/core.lock.json`; a imagem de referência dos testes e do pacote offline está em `deploy/assistant-image.lock.json`. A entrega segue Core primeiro, depois integração e publicação dos hosts.

## Configuração administrativa

Os parâmetros ficam em **Sistema → Assistente · IA**, exclusivamente para administrador. A API revalida essa autorização em leitura, alteração e consulta de modelos. O chat não monta configurações nem oferece atalhos para elas. Os modelos de conversa e transcrição são selecionados na lista consultada com a credencial da instalação, com busca e atualização; uma falha preserva a escolha existente.

## Respostas e arquivos

O agente prioriza a execução do pedido e apresenta o resultado confirmado, pendências e próximos passos necessários. Consulta a documentação internamente quando precisa esclarecer regras, sem repetir títulos, caminhos e versões dos manuais nas respostas normais. Referências só são apresentadas se solicitadas.

Resultados nativos são formatados localmente em resumos e tabelas, sem expor JSON, hashes ou identificadores internos. Consultas vazias e existência de mais páginas são explícitas. Os cartões de arquivos exibem nome, formato, tamanho e download; podem ser usados enquanto outra mensagem está em envio. Falhas no download oferecem nova tentativa, sem reenviar a solicitação de geração. A formatação não exige compartilhar resultados com o provedor.

Propostas de gravação continuam exigindo conferência e aprovação do conteúdo. Uma proposta não é apresentada como gravação concluída. A operação, o documento e o download mantêm as verificações de usuário, contexto e permissões nativas.

## Tempo real

As mensagens aparecem imediatamente com estado e duração. A resposta é acompanhada com o chat aberto. Anexos têm progresso de transferência, confirmação e erro; os originais permanecem na aplicação. A gravação mostra estado e duração; concluir inicia a transcrição e acrescenta o texto ao rascunho para revisão e envio. Cancelar descarta a captura.

## Atualização

O `.env` dos pacotes online inclui `ASSISTANT_CORE_IMAGE=ghcr.io/wkarts/argws-assistant-core:latest`. O Compose usa a variável e `pull_policy: always`. Atualize aplicação e serviço em conjunto, preservando credenciais e volumes. O pacote offline permanece fixado pela imagem registrada no manifesto. A instalação é atualizada pelo responsável pelo servidor; publicação no GitHub não altera automaticamente uma stack em execução.

## Validação

Os testes usam bancos descartáveis, arquivos sintéticos e transporte controlado de IA, sem cobrança nem dados reais. Cobrem respostas formatadas, arquivos, falhas e nova tentativa durante envio, configuração administrativa, escopo e permissões. Chromium valida computador e celular. O CI das PRs valida a construção Docker e a integração. Esses testes não comprovam, por si sós, que uma instalação já esteja atualizada.
