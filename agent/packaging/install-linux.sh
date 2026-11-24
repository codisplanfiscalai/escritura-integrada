#!/bin/sh
set -eu
exe=$(command -v escritura-sync)
mkdir -p "$HOME/.config/systemd/user"
case "$exe" in *\"*|*%*) exit 2;; esac
cat > "$HOME/.config/systemd/user/escritura-sync.service" <<UNIT
[Unit]
Description=Sincronização de XML do Escritura
After=network.target
[Service]
ExecStart="$exe" --service
Restart=always
RestartSec=5
UMask=0077
[Install]
WantedBy=default.target
UNIT
loginctl enable-linger "$(id -un)"
systemctl --user daemon-reload
systemctl --user enable --now escritura-sync.service
