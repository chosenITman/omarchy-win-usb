#!/usr/bin/env bash
# Remove omarchy-win-usb and put back the Garmin-only hotplug path.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")" && pwd)

if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
  if sudo -n true 2>/dev/null; then
    exec sudo -n bash "$ROOT/uninstall.sh" "$@"
  fi
  if [[ -x /usr/bin/omarchy-shell ]]; then
    omarchy-shell -q omarchy.polkit expect "bash $ROOT/uninstall.sh" "Uninstall omarchy-win-usb" || true
  fi
  exec pkexec bash "$ROOT/uninstall.sh" "$@"
fi

backup_dir=/var/lib/omarchy/windows/backups
hotplug=/usr/local/bin/omarchy-windows-usb-hotplug
rules=/etc/udev/rules.d/99-omarchy-windows-usb.rules
compose=/var/lib/omarchy/windows/docker-compose.yml

if [[ -f $backup_dir/omarchy-windows-usb-hotplug.original ]]; then
  install -m 0755 "$backup_dir/omarchy-windows-usb-hotplug.original" "$hotplug"
  echo "Restored $hotplug"
else
  rm -f "$hotplug"
fi

rm -f /usr/local/bin/omarchy-win-usb
rm -f /usr/local/libexec/omarchy-win-usb-apply
rm -f /usr/local/libexec/omarchy-win-usb-compose.py
rm -f /etc/pacman.d/hooks/99-omarchy-windows-usb.hook
rm -f /etc/omarchy/windows-usb.conf
systemctl disable --now omarchy-windows-usb-prepare.service >/dev/null 2>&1 || true
rm -f /etc/systemd/system/omarchy-windows-usb-prepare.service
systemctl daemon-reload || true

if [[ -f $rules ]] && grep -q 'Managed by omarchy-win-usb' "$rules"; then
  cat >"$rules" <<'EOF'
# Automatically hotplug Garmin USB devices (vendor 091e) into the Omarchy Windows VM
ACTION=="add", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ENV{PRODUCT}=="91e/*", RUN+="/usr/bin/systemctl start --no-block omarchy-windows-usb@add-$env{BUSNUM}-$env{DEVNUM}.service"
ACTION=="remove", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ENV{PRODUCT}=="91e/*", RUN+="/usr/bin/systemctl start --no-block omarchy-windows-usb@remove-$env{BUSNUM}-$env{DEVNUM}.service"
EOF
  chmod 0644 "$rules"
  udevadm control --reload-rules || true
  echo "Restored the Garmin-only udev rule"
fi

if [[ -f $backup_dir/docker-compose.yml.original ]]; then
  cp -a "$backup_dir/docker-compose.yml.original" "$compose"
  chown root:docker "$compose" 2>/dev/null || chown root:root "$compose"
  chmod 0640 "$compose"
  echo "Restored $compose from the pre-omarchy-win-usb backup."
  echo "A running Windows VM keeps its current devices until the next start."
fi

echo "Uninstalled omarchy-win-usb. Backups remain in $backup_dir."
