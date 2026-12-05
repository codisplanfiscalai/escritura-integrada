# Parâmetros e tempo real do agente

O pacote adota o SDK 0.7.0 e a imagem candidata validada na PR #10 do núcleo,
fixada por digest. A aplicação usa a mesma revisão no SDK e no serviço de IA.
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

- Núcleo: `5c62d471a83ce97a9e0e994cdac49a2f2b3f84c6`.
- Imagem: `ghcr.io/wkarts/argws-assistant-core@sha256:42f3cbe4a1bd50fadf7922642cdc1bf17d9c043d2b68519f93da6cae1b3b2e43`.
- Hash agregado do SDK: `158d304f1396bfccafd9d5fab0d0890f23b53ff1f7c5fa711226b4ac99513b81`.
- CI do núcleo: https://github.com/wkarts/ARGWS-Assistant-CORE/actions/runs/47555016159

## Limites das provas

Os testes locais usam bancos descartáveis, documentos sintéticos e transporte de
IA controlado. O navegador usa microfone sintético, sem captar voz de pessoas.
Essas provas não consomem API real nem comprovam uma atualização de produção.
A aprovação de merge continua separada da validação e abertura das PRs.

## Validação desta alteração

O CI do núcleo passou com 100 testes Python, navegador desktop/celular e imagem Docker.
Na aplicação: 17 testes do adaptador aprovados (12 casos legados ignorados), 9 testes de distribuição e compilação Vue aprovados.
O teste integrado validou três mensagens consecutivas, anexos e transcrição automática no rascunho em desktop e celular, preservando o texto já digitado.
