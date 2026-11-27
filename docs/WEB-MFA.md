# Verificação em duas etapas do Escriture Web

Cada usuário pode ativar a proteção no ícone de escudo ao lado do seu nome. Confirme a senha atual e copie a chave para um autenticador TOTP (SHA-1, seis dígitos, período de 30 segundos). O primeiro código confirma a posse da chave. Salve os dez códigos descartáveis fora do Escriture: eles só aparecem nessa confirmação. Na próxima entrada, informe a senha e depois um código do autenticador ou um código de recuperação. Não é possível desativar apenas com a senha. O modo demonstração não permite configurar este recurso.

O desafio de login não dá acesso a nenhuma rota autenticada, expira em cinco minutos e tem limite persistente de tentativas por conta. A ativação e a desativação encerram as outras sessões e renovam a sessão atual sem perder a empresa ou módulo ativos. O relógio do servidor e o do dispositivo devem estar sincronizados. Para substituir códigos de recuperação, desative com senha e prova e em seguida configure novamente; ambas as operações ficam na trilha de auditoria.

## Operação e restauração

- A chave de criptografia usa o diretório privado já existente do cofre de recepção (`ESCRITURA_RECEPTION_VAULT_DIR` no Compose), mas fica em um arquivo separado do A1 e fora do banco. Preserve o volume privado em upgrades e guarde sua cópia separadamente do backup do banco. No Windows, o cofre usa proteção do usuário do sistema operacional.
- Os backups do banco não contêm a chave externa. Perder o cofre impede verificar TOTP; um código de recuperação previamente guardado ainda funciona, e permite desativar com a senha atual. Sem chave nem códigos, não há desvio de 2FA pela interface.
- Use restauração isolada antes da promoção. Como a restauração recupera o estado histórico dos fatores, códigos consumidos ou contas alteradas depois do backup podem reaparecer. Antes de reabrir o acesso, invalide as sessões conforme o procedimento de recuperação da instalação e reprovisione os fatores afetados.
- Não há exigência global de 2FA; o comportamento sem adesão e as integrações de máquina existentes não mudam.

A inscrição aceita QR Code gerado localmente e chave manual, ambos vinculados ao registro vigente da instalação. Também é possível abrir **Meu 2FA** em Sistema → Registro do sistema → Usuários, perfis e segurança.
