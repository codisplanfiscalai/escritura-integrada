# Apuração assistida no Escritura Integrada

Abra **Fiscal → Apuração assistida** e selecione a empresa e a competência. A aba **Documentos e Fisco** abre a posição local e as observações da autoridade, com histórico por chave e acesso aos originais. **Escriturado** utiliza as memórias existentes de IBS e CBS, inclusive o indicador de origem alterada. A rotina fiscal de ajustes e finalização interna permanece acessível pelo botão da aba.

## Integração com o emissor

Emita uma credencial do serviço de integrações para a empresa com o escopo `assisted:ingest`. O delegante precisa da permissão de criar apurações e da permissão para emitir credenciais. Após receber o protocolo, o emissor envia o XML processado. Uma resposta 200 identifica o arquivo registrado. O mesmo conteúdo pode ser reenviado.

```http
POST /integrations/v1/companies/{id}/assisted/xml?env=beta-producao
Authorization: Bearer <credencial do Escritura para esta empresa>
Content-Type: application/xml

<XML processado>
```

Para homologação, use `piloto-producao-restrita`. O XML entra pela API ou pelo botão de importação. O trabalhador também percorre os recibos já gravados pela recepção NF-e/ADN, inclusive os anteriores à atualização. O painel aberto relê os dados locais em intervalos de cinco segundos, enquanto a guia estiver ativa. A latência de autorização, envio pelo emissor, distribuição e indexação se soma a esse intervalo.

A fonte XML representa o documento informado pelo emissor ou obtido pela recepção. O leitor confere estrutura, ambiente, interveniente e, nos documentos processados de mercadorias, chave e situação do protocolo. Uma importação manual não comprova autenticidade criptográfica. Os totais usam os campos de destaque dos leiautes reconhecidos. Evidências que não tragam essa informação ficam sem valor. O cancelamento autorizado de NF-e vincula-se pela chave inclusive quando chega em outro mês. Eventos de outros modelos exigem conferência de cobertura. O destaque de uma entrada tem finalidade documental. A apropriação de crédito vem do extrato de crédito. Uma diferença sinaliza a necessidade de conferir a natureza e o momento da operação.

## CBS por empresa

1. Abra **Cadastros → Empresas → Editar → Reforma tributária → CBS** e selecione o ambiente. Para obter a primeira credencial, o titular ou procurador entra com a conta gov.br, seleciona o contribuinte e usa **Gerar Credencial de Acesso**. O certificado digital vinculado ao CPF é uma das opções de login no portal. A autenticação da API usa o Client ID e o Client Secret emitidos pela Receita. [Orientação da Receita Federal](https://www.gov.br/receitafederal/pt-br/assuntos/noticias/2026/novembro/receita-federal-libera-acesso-as-novas-apis-de-apuracao-da-cbs/)
2. Se a credencial já estiver cadastrada, clique em **Habilitar CBS**. No primeiro cadastro, informe o Client ID e o Client Secret. Se o titular da credencial for diferente da empresa aberta, informe o CPF ou CNPJ que aparecerá no campo `niConsumidor`. O Escritura verifica a credencial e agenda a primeira consulta de débitos e créditos. As próximas ocorrem a cada 24 horas. O servidor obtém os tokens de acesso automaticamente. [Documentação da API](https://docs.receitafederal.gov.br/apuracao-cbs/)
3. **Pausar consultas** interrompe novas aberturas agendadas e preserva a credencial. **Ajustes avançados** permite escolher consultas manuais ou a cada 8, 12 ou 24 horas, ajustar os endereços do ambiente, restringir os hosts de download ou incluir pagamentos e recolhimentos autorizados. Para uma consulta avulsa, use **Consultar CBS** na Apuração Assistida. Cada serviço tem sua cota e o sistema reaproveita um tíquete em processamento.
4. Confira situação, tíquete e horário. O trabalhador obtém o token, abre a solicitação com webhook vazio, acompanha o processamento, pede uma URL assinada e baixa o original sem Bearer. Valida matriz, consumidor e tíquete antes de gravar os movimentos. Conteúdo incompatível recebido pela API fica arquivado para diagnóstico.
5. Em caso de resposta incerta à abertura, use **Informar tíquete** após identificar a solicitação no serviço oficial. A reserva impede outra abertura automática do mesmo tipo até a recuperação. Se o serviço comprovar que o pedido não foi aceito, encerre a tentativa na tela de sincronização para liberar nova abertura.

O Escritura reserva até quatro solicitações por serviço e credencial em 24 horas na instalação, inclusive quando a credencial atende várias empresas. O serviço pode devolver HTTP 429 se outro sistema já consumiu a cota. O processamento remoto pode levar até quatro horas. A Receita limita a consulta incremental a oito dias quando houve solicitação concluída nos últimos três meses. Na carga inicial aplicável, a busca começa no primeiro dia do mês. Uma lacuna requer recuperar o arquivo ou conferir o período no portal.

O cadastro persiste o segredo criptografado com chave da instalação fora do banco. O cofre usa o diretório protegido configurado em `ESCRITURA_RECEPTION_VAULT_DIR`. Ao restaurar a instalação, restaure a chave correspondente. Opcionalmente, o serviço aceita um arquivo privado `<base8>-<ambiente>.json` no diretório `ESCRITURA_CBS_CREDENTIALS`, com os mesmos campos: client_id, client_secret, consumer, token_url, api_url e download_hosts. O cadastro da tela tem prioridade. Em POSIX, o arquivo precisa pertencer à conta do serviço e ter modo 0600.

## IBS por operação

Para trabalhar com arquivos, baixe o extrato autorizado no Portal do Contribuinte e use **Importar arquivo → Extrato de movimentos IBS**. O leitor usa o cabeçalho do MOC, confere a quantidade de operações, valida a relação do contribuinte e registra os lançamentos por ID da operação e ID do movimento. Arquivos repetidos ou partes sobrepostas com o mesmo lançamento mantêm seu valor uma única vez. Valores contraditórios ficam em conferência. O painel identifica a variação observada do débito em aberto no período do lançamento. O saldo acumulado exige a série histórica completa.

Configure o recebimento em **Cadastros → Empresas → Editar → Reforma tributária → IBS**. Informe os endereços e as credenciais do ambiente habilitado. Os segredos ficam criptografados. O cadastro também utiliza o perfil existente em `ESCRITURA_IBS_CREDENTIALS/<id da empresa no Escritura>-<ambiente>.json` quando a empresa ainda usa a configuração por arquivo. A especificação pública descreve o conteúdo e o fluxo. O operador deve confirmar a rota de obtenção de arquivo fornecida à empresa.

| Campo do perfil IBS | Conteúdo |
| --- | --- |
| tax_id | CNPJ da empresa ativa |
| client_id e client_secret | Credencial CGIBS do ambiente |
| registration_url | URL HTTPS de habilitação no CGIBS |
| download_template | URL HTTPS de obtenção por arquivo, com o marcador literal `{idArq}` e, se necessário, `{idSolic}` |
| webhook_url | URL pública HTTPS do Escritura em `/integrations/v1/companies/{id}/assisted/ibs/{ambiente}` |
| token_contrib | Segredo do callback gerado pelo operador, de pelo menos 24 caracteres |

Em **Sincronização**, selecione o ambiente e acione **Habilitar integração IBS**. O callback valida o token e o CNPJ, registra a lista de partes em uma transação e retorna. O trabalhador baixa cada parte com a credencial daquele ambiente. Aceita JSON ou ZIP de JSON com limite de 8 MiB por arquivo e por conteúdo expandido. Retoma falhas de transporte e mostra quantas partes faltam. Enquanto uma solicitação tiver partes pendentes, a soma do movimento de IBS fica suspensa.

## Conferência e implantação

- **Documentos e Fisco** usa a competência de emissão da NF-e e a competência declarada da NFS-e. A coluna Escrituração informa a competência efetivamente registrada para aquela chave na empresa. O governo pode consolidar a CBS por CNPJ base. Para filiais cadastradas separadamente, confira o conjunto de documentos da matriz antes de concluir a conferência da pessoa jurídica.
- O filtro de posições inicia nas APIs oficiais. A inclusão de arquivos manuais é expressa e a origem é visível no histórico. Zero declarado, ausência de retorno e conflito são situações distintas.
- Pagamentos do contribuinte e recolhimentos como adquirente são perspectivas distintas. Os principais, multas, juros e totais constam da evidência do DARF. O painel preserva o valor informado pela autoridade sem descontar novamente as parcelas já imputadas.
- A base utilizada é a transacional do backend da branch develop. A instalação cria as tabelas na inicialização. Os arquivos originais, índices, tíquetes, movimentos e histórico são persistentes. Use o backup da aplicação antes de atualizar.
- Para homologar, envie no Piloto um XML de teste da empresa, acompanhe um débito e um crédito com credencial autorizada e confronte os mesmos documentos, valores, ambiente e atualização com o portal. Para o IBS, confira uma notificação com duas partes, o reenvio e a recuperação de uma parte indisponível.
- Ajustes formais perante o Fisco, conclusão oficial, ressarcimento e emissão de DARF dependem de canais e permissões próprios. O módulo implementa a conferência, a leitura e a conciliação de evidências. As ações fiscais da aplicação mantêm os efeitos documentados na memória interna.

[Contratos de apuração CBS](https://docs.receitafederal.gov.br/apuracao-cbs/) · [Limites de consulta](https://docs.receitafederal.gov.br/apuracao-cbs/faq.html) · [MOC da integração IBS](https://cgibs.gov.br/apuracao-assistida-do-ibs)
