# Monitor Fiscal do Escriture

Abra **Fiscal → Monitor Fiscal** na empresa de trabalho. Para enviar uma pasta automaticamente:

1. Abra **Instalações do sincronizador**, escolha a matriz ou filial e emita o token da instalação. Use a URL HTTPS da sua instância do Escriture.
2. Em **Baixar sincronizador de pastas**, obtenha o Escritura Sync da plataforma. No aplicativo, abra **Cadastros → Empresas → Configurar**, confira o CNPJ e vincule a instalação usando a URL e o token.
3. No desktop, **Ferramentas → Sincronização → Monitor Fiscal** mostra o destino, a última varredura e permite pausar ou retomar o monitor. Selecione as pastas autorizadas e, se necessário, marque a leitura de subpastas. Ajuste as extensões e o intervalo de varredura. Habilite o serviço para continuar com a janela fechada.
4. A fila local preserva os bytes até o Escriture confirmar o recebimento. A tela central mostra os protocolos e identifica a instalação de origem. O painel de instalações mostra os últimos contadores informados pela estação. A data ao lado dos contadores indica quando foram medidos. Agentes anteriores continuam enviando documentos.

**Receber XML ou ZIP** aceita vários arquivos, até 8 MiB por arquivo. Escolha a filial antes do envio. Com o filtro de todos os estabelecimentos, o recebimento manual usa a matriz indicada na tela. O protocolo identifica o original e, para um ZIP, cada membro tem seu próprio resultado. Um reenvio do mesmo conteúdo, na mesma origem e estabelecimento, recupera o protocolo anterior.

Busque por nome, protocolo ou chave, abra o detalhe para conferir o resultado e use **Reprocessar** quando o protocolo estiver parcial ou em revisão. **Exportar XMLs disponíveis** gera um ZIP por seleção com os originais aceitos, organizados por estabelecimento e competência. O download individual do original recebido continua disponível para conferência.

Os contadores da fila (pendentes, com erro e pausado) seguem na verificação de vínculo com a instalação do Escriture. Nomes e caminhos locais ficam fora desse informe. A recepção utiliza as permissões fiscais de leitura, importação e exportação. O vínculo de instalações exige as permissões de integrações. O monitor desktop usa apenas o token da sua instalação do Escriture. Em paralelo, **Integrações → NF-Stock** busca os XMLs da conta autorizada no servidor, com os parâmetros e o controle por NSU já cadastrados. Os respectivos protocolos aparecem com origem **NF-Stock** e a própria integração controla o reprocessamento. Os agendamentos de serviços fiscais oficiais continuam sob controle da empresa no cadastro do certificado.
