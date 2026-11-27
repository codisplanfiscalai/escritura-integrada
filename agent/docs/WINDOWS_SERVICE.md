# Serviço Windows

O template possui estrutura para serviço Windows. Na Etapa 2.2, os comandos executam `sc.exe`. Em serviço:

- Não abrir splash.
- Não abrir janela.
- Inicializar banco, logs, API e workers.
- Registrar status.

Comandos previstos:

```text
app_service_install
app_service_uninstall
app_service_start
app_service_stop
app_service_restart
app_service_status
```

## Instalação inicial do Escritura Sync

Na primeira instalação interativa, o instalador oferece o vínculo por URL HTTPS, CNPJ e token emitido pelo Escritura. Adicione as pastas autorizadas, confira a empresa retornada pela API e salve. Se estiver offline, escolha **Configurar depois** e faça o vínculo no aplicativo. O modo silencioso continua disponível para distribuição automatizada.

O vínculo Windows é protegido pelo DPAPI da conta que configurou o Sync. Ao optar pelo serviço, autorize a instalação e use essa mesma conta, com direito de logon como serviço. A conta precisa ter acesso efetivo às pastas configuradas. Em rede, use o caminho UNC da origem.

Ao atualizar, mantenha o perfil e a conta Windows usados anteriormente. A primeira abertura do perfil na versão com DPAPI migra o token existente. A fila permanece no diretório de dados da conta. Uma configuração já existente pode ser editada no aplicativo.
