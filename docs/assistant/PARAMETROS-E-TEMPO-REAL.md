# Parâmetros e tempo real do agente

O pacote adota o SDK 0.7.1 publicado depois do merge da PR #13 do núcleo,
com imagem fixada por digest. A aplicação usa a mesma revisão no SDK e no serviço de IA.
A integração mantém as permissões, a sessão e o contexto nativos.

- Lista de modelos consultada com a credencial da instalação, busca e seleção
  persistente nos parâmetros. Falha na consulta preserva o modelo escolhido.
- Interface e documentação de uso sem marca de provedor. Adaptador atual separado
  do motor; não há troca automática de modelo ou de provedor.
- Mensagem imediata, estados de envio e acompanhamento progressivo com a janela
  aberta. Uma atualização atrasada não remove a mensagem pendente.
- Progresso de anexos em bytes/percentual do transporte nativo, tempo de envio,
  validação e confirmação. Sessão, CSRF e cancelamento por contexto preservados.
- Gravação com estado e duração; concluir transcreve automaticamente e acrescenta
  o texto ao rascunho, para revisão e envio. Descarte impede resultado tardio.

## Origem e integridade

- Núcleo: `f8383104d46f2c57c8f2577520dca989184a3dc0`.
- Imagem de referência do SDK/testes/offline: `ghcr.io/wkarts/argws-assistant-core@sha256:07ec7e1babd9a759e14eaa1c240c1057ec7b15084d7d77387d449c2a29b102bc`.
- Hash agregado do SDK: `4a05c383d63f5e05249fc3e0dbff4ecb2a2b6aa39f2755a8254f505b5e48467b`.
- CI do núcleo: https://github.com/wkarts/ARGWS-Assistant-CORE/actions/runs/47563124444

## Limites das provas

Os testes locais usam bancos descartáveis, documentos sintéticos e transporte de
IA controlado. O navegador usa microfone sintético, sem captar voz de pessoas.
Essas provas não consomem API real nem comprovam uma atualização de produção.
A aprovação de merge continua separada da validação e abertura das PRs.

## Validação desta alteração

O CI do núcleo passou com 100 testes Python, navegador desktop/celular e imagem Docker.
Na aplicação: 17 testes do adaptador aprovados (12 casos legados ignorados), 9 testes de distribuição e compilação Vue aprovados.
O teste integrado validou três mensagens consecutivas, anexos e transcrição automática no rascunho em desktop e celular, preservando o texto já digitado.

## Correção da interface antiga em uma aplicação atualizada

O SDK 0.7.1 serve JavaScript e CSS do pacote da aplicação, sem buscar arquivos do serviço privado antigo. A configuração confere a versão do serviço com a do SDK. Na atualização, o Compose instalado precisa receber o digest desta release; pull/reinício de uma referência antiga não atualiza o agente. A verificação final exige recarregar a aplicação e conferir os recursos no chat.

Origem: Core `f8383104d46f2c57c8f2577520dca989184a3dc0`; 124 testes Python e CI de navegador/Docker aprovados. README e manuais incluídos no conhecimento do agente atualizados. As provas automatizadas não significam que a instalação de um cliente já tenha sido atualizada.

Validação local da atualização: 27 testes de adaptador/distribuição aprovados e 17 casos legados ignorados; 34 testes de distribuição/infraestrutura aprovados; compilação Vue aprovada. CI integrado e publicação são conferidos na PR correspondente.

## Imagem no ambiente de implantação

O `.env` dos pacotes online inclui `ASSISTANT_CORE_IMAGE=ghcr.io/wkarts/argws-assistant-core:latest`. O Compose consulta o registro em pull/up (`pull_policy: always`) e permite selecionar outra referência pela mesma variável. O digest acima permanece a referência validada do SDK e do pacote offline. Preserve configurações e volumes ao atualizar a aplicação e o Core.
