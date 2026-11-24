# Escrituração de serviços prestados e tomados

## Base da implementação

A revisão partiu de `develop@4c56c27` (0.9.1-dev.2). As PRs #84, #86, #88 e #89 já integravam o transporte mTLS, o acervo de XMLs do ADN, os retornos da distribuição NF-e, o leitor nacional de serviços e a confirmação fiscal. A PR #90 integrou PostgreSQL operacional e a #91 integrou a Apuração Assistida.

| Componente | Situação encontrada |
| --- | --- |
| Distribuição e A1 | O cofre da empresa, o verificador de identidade do certificado, o recibo por tentativa e a transação do cursor já existem. O botão de consulta ainda depende da janela de espera no cliente. |
| NFS-e nacional | O leitor identifica prestador e tomador e preserva os dados declarados. O vínculo de estabelecimento, a história de perfis por vigência e a trilha de eventos exigem tratamento adicional. |
| Escrituração | A importação oferece prévia, seleção e confirmação. A apresentação do livro de mercadorias ainda inclui documentos de serviço. |
| Contábil | O plano da empresa, os modelos vigentes, o diário, a validação de partidas e o estorno são reutilizáveis. É necessário tratar a composição das retenções e distinguir pagamento de reconhecimento por competência. |
| Origem e conferência | Um XML idêntico pode chegar pela distribuição ou por arquivo. O hash verifica bytes. O registro deve conservar os dois recebimentos e a chave fiscal. |

A referência funcional fornecida foi conferida no arquivo `nfse_rebuild_relay_20261104.txt` (SHA-256 `6e40ee6e0f003f835d97244627370f9f61995ee5953a60222b3d525c57b7cdc1`), especialmente `src/nfse/adn.py` e o OpenAPI de contribuintes. O cliente usa o NSU exclusivo, `lote=true`, o CNPJ de consulta quando aplicável e o XML compactado retornado pelo ADN.

### Contratos públicos consultados

- [Manual do contribuinte ADN v1.1 de 03/11/2026](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual/manual-municipios-apis-adn-sistema-nacional-nfs-e-v1-1-20261103.pdf)
- [URLs de produção e produção restrita por serviço](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/apis-prod-restrita-e-producao)
- [Leiautes e esquemas XSD de produção](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/documentacao-atual)
- [Documentação de homologação](https://www.gov.br/nfse/pt-br/biblioteca/documentacao-tecnica/producao-restrita)
- [NT 2014.002 v1.40 de distribuição NF-e](https://www.nfe.fazenda.gov.br/portal/exibirArquivo.aspx?conteudo=uWO2d%2FgTuWg%3D)
- [Orientações da Receita Federal sobre EFD-Contribuições](https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/perguntas-frequentes/sped/efd-contribuicoes/efdc)
