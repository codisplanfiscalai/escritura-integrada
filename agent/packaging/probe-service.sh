#!/bin/bash
set -euo pipefail
case "$(uname -s)" in
  Darwin)
    label=system/br.com.codisplan.escritura.sync
    sudo sh packaging/install-macos.sh
    trap 'sudo launchctl bootout "$label"' EXIT
    for i in {1..30}; do
      manager_pid=$(sudo launchctl print "$label" | awk '$1=="pid" && $2=="=" {print $3;exit}')
      if [[ -n "$manager_pid" ]] && pgrep -P "$manager_pid" -f '(^| )--worker( |$)' >/dev/null; then break; fi
      sleep 1
    done
    sudo launchctl print "$label" | grep 'state = running'
    pgrep -P "$manager_pid" -f '(^| )--worker( |$)' >/dev/null
    ;;
  Linux)
    sudo loginctl enable-linger "$(id -un)"
    sudo systemctl start "user@$(id -u).service"
    export XDG_RUNTIME_DIR="/run/user/$(id -u)"
    export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
    sh packaging/install-linux.sh
    trap 'systemctl --user disable --now escritura-sync.service' EXIT
    systemctl --user is-enabled escritura-sync.service
    systemctl --user is-active escritura-sync.service
    manager_pid=$(systemctl --user show escritura-sync.service -p MainPID --value)
    for i in {1..30}; do pgrep -P "$manager_pid" -f '(^| )--worker( |$)' >/dev/null && break; sleep 1; done
    pgrep -P "$manager_pid" -f '(^| )--worker( |$)' >/dev/null
    ;;
esac
echo 'Gerenciador nativo iniciou o supervisor e o processo de sincronização.'
