#!/usr/bin/env bash
# Install omarchy-win-usb. Re-running is safe and keeps the first hotplug backup.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")" && pwd)

if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
  if sudo -n true 2>/dev/null; then
    exec sudo -n bash "$ROOT/install.sh" "$@"
  fi
  if [[ -x /usr/bin/omarchy-shell ]]; then
    omarchy-shell -q omarchy.polkit expect "bash $ROOT/install.sh" "Install omarchy-win-usb" || true
  fi
  exec pkexec bash "$ROOT/install.sh" "$@"
fi

install -d -m 0755 /usr/local/bin /usr/local/libexec /etc/pacman.d/hooks /var/lib/omarchy/windows/backups

hotplug_dest=/usr/local/bin/omarchy-windows-usb-hotplug
hotplug_backup=/var/lib/omarchy/windows/backups/omarchy-windows-usb-hotplug.original
if [[ -f $hotplug_dest && ! -f $hotplug_backup ]]; then
  cp -a "$hotplug_dest" "$hotplug_backup"
  echo "Backed up the previous hotplug script to $hotplug_backup"
fi

install -m 0755 "$ROOT/bin/omarchy-win-usb" /usr/local/bin/omarchy-win-usb
install -m 0755 "$ROOT/bin/omarchy-windows-usb-hotplug" "$hotplug_dest"
install -m 0755 "$ROOT/libexec/omarchy-win-usb-apply" /usr/local/libexec/omarchy-win-usb-apply
install -m 0755 "$ROOT/libexec/omarchy-win-usb-compose.py" /usr/local/libexec/omarchy-win-usb-compose.py
install -m 0644 "$ROOT/hooks/99-omarchy-windows-usb.hook" /etc/pacman.d/hooks/99-omarchy-windows-usb.hook
install -m 0644 "$ROOT/systemd/omarchy-windows-usb-prepare.service" /etc/systemd/system/omarchy-windows-usb-prepare.service
systemctl daemon-reload
systemctl enable --now omarchy-windows-usb-prepare.service

echo "Installed omarchy-win-usb."
echo "Add a device with: omarchy-win-usb add"
echo "Garmin 091e is unchanged until you add or sync a device, which rewrites the udev rules and keeps that Garmin rule."
