#!/bin/sh
# Instala o supervisor de inicialização para a conta que possui o vínculo e o A1.
set -eu
if [ "$(id -u)" != 0 ]; then echo 'Execute como administrador.' >&2; exit 1; fi
action=${1:-}
case "$(uname -s)" in
    Linux) supervisor=systemd ;;
    Darwin) supervisor=launchd ;;
    *) exit 2 ;;
esac
unit=escriture-monitor.service
label=br.com.escriture.monitor
plist=/Library/LaunchDaemons/$label.plist
if [ "$action" = remover ]; then
    if [ "$supervisor" = systemd ]; then
        systemctl disable --now "$unit"
        rm -f "/etc/systemd/system/$unit"
        systemctl daemon-reload
    else
        launchctl bootout "system/$label" || true
        rm -f "$plist"
    fi
    exit 0
fi
if [ "$action" != instalar ] || [ "$#" != 2 ]; then
    echo 'Uso: escriture-monitor-servico instalar CONTA | remover' >&2; exit 2
fi
account=$2
case "$account" in ''|-*|*[!A-Za-z0-9_.-]*) echo 'Conta inválida.' >&2; exit 2 ;; esac
uid=$(id -u "$account")
if [ "$uid" = 0 ]; then echo 'Informe uma conta não administrativa para a coleta.' >&2; exit 2; fi
if [ "$supervisor" = systemd ]; then
    cat > "/etc/systemd/system/$unit" <<EOF
[Unit]
Description=Escriture Monitor
After=network.target
[Service]
User=$uid
ExecStart=/usr/bin/escriture-monitor executar
Restart=on-failure
RestartSec=15
UMask=0077
NoNewPrivileges=yes
[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload
    systemctl enable "$unit"
    systemctl restart "$unit"
else
    tmp=$(mktemp /Library/LaunchDaemons/.escriture-monitor.XXXXXX)
    trap 'rm -f "$tmp"' EXIT
    cat > "$tmp" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>Label</key><string>$label</string>
<key>UserName</key><string>$account</string>
<key>ProgramArguments</key><array><string>/usr/local/bin/escriture-monitor</string><string>executar</string></array>
<key>RunAtLoad</key><true/>
<key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
<key>ThrottleInterval</key><integer>15</integer>
</dict></plist>
EOF
    user_home=$(dscl /Search -read "/Users/$account" NFSHomeDirectory)
    user_home=${user_home#NFSHomeDirectory: }
    case "$user_home" in /*) ;; *) echo 'Diretório pessoal da conta indisponível.' >&2; exit 1 ;; esac
    plutil -insert EnvironmentVariables -dictionary "$tmp"
    plutil -insert EnvironmentVariables.HOME -string "$user_home" "$tmp"
    plutil -lint "$tmp"
    chmod 644 "$tmp"
    mv -f "$tmp" "$plist"
    launchctl bootout "system/$label" 2>/dev/null || true
    launchctl bootstrap system "$plist"
fi
