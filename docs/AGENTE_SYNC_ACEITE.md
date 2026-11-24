# Escritura Sync: critérios de aceite da correção

O código do agente, o arquivo original do template, o mapa de derivação e as instruções estão em [agent/README.md](../agent/README.md). Os jobs “Validação do agente Tauri” e “Instaladores do Escritura Sync” registram a execução dos critérios por revisão e plataforma.

## Base e interface

- Partir do código do template Tauri existente. Apresentar o mapa do que foi mantido, adaptado e removido. Preservar a navegação, bandeja, configurações, execução em segundo plano e instaladores que servem ao sincronizador; não trocar a aplicação por uma interface improvisada.
- Entregar configuração de URL, pareamento, fontes autorizadas, fila, diagnóstico e histórico. Mostrar a diferença entre encontrado, aguardando, aceito pelo servidor e pendente de revisão. Nenhum dado tributário deve ser transmitido ao Fisco por este agente.

## Instância única e sincronização

- Segunda abertura da interface deve ativar a instância existente sem abrir outra janela independente. Dois processos não podem alimentar ou drenar a mesma fila ao mesmo tempo. Com o serviço ativo, a interface administra o serviço existente; não inicia outro worker. Testar corrida no primeiro arranque, saída, encerramento anormal e reinício com a janela fechada.
- Preservar os arquivos de origem. A fila deve sobreviver a reinício e indisponibilidade de rede. Só marcar entrega com recibo persistido. Simular perda da resposta após gravação: reenviar sem duplicar documentos ou operações. Manter invalidado/sem vínculo para revisão, sem descartar.
- Usar apenas comunicação de saída para o servidor e configurações por instalação. Não colocar segredos ou dados reais no repositório. Não ativar fontes externas não aprovadas.

## Atualizador e verificação

- Testar instalação, execução nativa em segundo plano e bloqueio da segunda instância no Windows, macOS e Linux. Informar separadamente o que foi compilado, instalado e exercitado em cada plataforma.
- Verificar assinatura e versão do pacote. Simular atualização inválida ou que não inicia, recuperar a versão anterior verificada e provar que fila, fontes, configuração e pareamento são preservados.

Esta mudança deve permanecer separada da promoção para main, da migração PostgreSQL e da Apuração Assistida. Reaproveitar o contrato de recepção publicado; quando ele ainda não estiver na base, executar testes de contrato e registrar em separado a homologação integrada. Não mesclar ou implantar sem revisão.
