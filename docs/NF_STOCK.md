# NF-Stock

Abra **Integrações → NF-Stock**, selecione a empresa pelo F8, informe o código CRM e o token MS-Exportação gerado na Alterdata. Selecione os CNPJs autorizados e, se necessário, o intervalo de sincronização. Após salvar, **Testar conexão** consulta a API em leitura. **Sincronizar ou retomar** usa o último NSU confirmado para o estabelecimento. Os XMLs estão disponíveis em **Apuração assistida → Recepção de integrações** para conferência.

O token usa o diretório de chaves do cofre do Escritura. Preserve esse diretório ao mover a instalação. A configuração e a coleta precisam de permissão de integrações. A coleta e o agendamento também exigem a permissão de importação fiscal.

A integração usa o endpoint [MS-Exportação oficial](https://docs-nfstock.pack.alterdata.com.br/), com XML habilitado e sem seguir URLs retornadas pelo provedor. Páginas já salvas podem ser relidas após falha sem duplicar o mesmo conteúdo na origem. A coleta avança após conferir a consistência de todas as páginas da consulta. Um lote acima de 40 páginas de 25 itens exige delimitação da origem ou exportação XML/ZIP, pois o código preserva o cursor até completar a consulta. Para períodos fora da cobertura incremental, use a exportação autorizada da Alterdata. A cobertura retroativa e a origem de notas de saída da Bahia dependem da confirmação na conta autorizada.

O histórico informa falhas e lotes parciais. Quando o provedor aplicar limite de consultas, aguarde o intervalo indicado antes de retomar. Em **Protocolos para revisar**, o reprocessamento reaproveita o mesmo XML preservado e o protocolo, sem consultar novamente o provedor nem alterar o cursor.

O cancelamento registrado de CT-e modelo 57 fica aguardando o original quando o XML autorizado não chegou. A vinculação exige a mesma chave, o mesmo ambiente, um CNPJ participante e o protocolo de autorização indicado pelo evento. Um retorno incompatível segue para revisão. Essa interpretação é exercitada com XMLs sintéticos. A presença de eventos na API MS-Exportação deve ser confirmada na conta autorizada.
