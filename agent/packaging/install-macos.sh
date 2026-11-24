#!/bin/sh
set -eu
target=/Library/LaunchDaemons/br.com.codisplan.escritura.sync.plist
account=${SUDO_USER:?Execute com sudo a partir da conta que realizou o pareamento}
exe='/Applications/Escritura Sync.app/Contents/MacOS/escritura-sync'
test -x "$exe"
case "$account" in *[!a-zA-Z0-9_.-]*|'') exit 2;; esac
umask 022
/usr/bin/install -o root -g wheel -m 644 /dev/null "$target"
cat > "$target" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict><key>Label</key><string>br.com.codisplan.escritura.sync</string><key>UserName</key><string>$account</string><key>ProgramArguments</key><array><string>$exe</string><string>--service</string></array><key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>Umask</key><integer>63</integer></dict></plist>
PLIST
plutil -lint "$target"
launchctl bootstrap system "$target"
