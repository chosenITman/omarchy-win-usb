# Specification: `omarchy-win-usb` (`usbhotplugin`)

## 1. Repository & Project Paths
- **Local Working Directory:** `/work/hotplugin` (or `~/Work/hotplugin` — resolve relative to the current repo root where this spec is saved)
- **Forgejo Repository:** `usbhotplugin`
- **Deliverable Structure:** Build the full repository cleanly inside `/work/hotplugin` (`README.md`, `install.sh`, `uninstall.sh`, `bin/omarchy-win-usb`, `libexec/omarchy-win-usb-apply`, `hooks/99-omarchy-windows-usb.hook`, etc.) ready to commit and push to Forgejo (`usbhotplugin`).

## 2. System Findings (Already Verified on Host)
- **VM Script & Compose:** `/usr/bin/omarchy-windows-vm` (symlinked from `/usr/share/omarchy/bin`) manages `/var/lib/omarchy/windows/docker-compose.yml` (`root:docker`, mode `0640`). Reinstalling regenerates it from a template without custom USB lines.
- **Existing Bus & Cgroup Setup:** The live compose file already has `device_cgroup_rules: ["c 189:* rwm"]` and bind mounts `/dev/bus/usb` and `/run/udev` (read-only), plus `ARGUMENTS` containing `-rtc base=localtime,clock=host,driftfix=slew -device usb-host,vendorid=0x091e,id=garmin_boot`.
- **Existing Hotplug Architecture:**
  - `/etc/udev/rules.d/99-omarchy-windows-usb.rules` (currently matches vendor `091e` only) triggers `/etc/systemd/system/omarchy-windows-usb@.service`.
  - That service invokes `/usr/local/bin/omarchy-windows-usb-hotplug`, which sends `device_add` / `device_del` commands to QEMU's monitor socket (`/run/shm/monitor.sock` inside the `omarchy-windows` container; `ACPI_SOCKET` in `/run/power.sh`, `QEMU_DIR=/run/shm`).
- **USB 1.1 / 2.0 Issue:** The default guest controller is `qemu-xhci`. USB 1.1 full-speed devices (such as the Brother PT-E310BT `04f9:2201`) fail to enumerate on `qemu-xhci` and require an emulated USB 2.0 EHCI controller (`-device usb-ehci,id=ehci`) in `ARGUMENTS` and `bus=ehci.0` when attaching via QEMU `device_add` or boot arguments.

## 3. Goal
Build `omarchy-win-usb` in `/work/hotplugin` (repo `usbhotplugin`) to extend Omarchy's native Garmin hotplug architecture to any user-selected USB device (starting with the Brother PT-E310BT `04f9:2201`), adding optional `EHCI` bus support, clean `usblp`/driver handling if needed, and automatic survival across `omarchy-windows-vm` updates.

## 4. Components to Build

### 4.1 Config File (`/etc/omarchy/windows-usb.conf`)
Line-delimited list (`root:root`, `0644`) of user-configured devices (preserving Garmin `091e` separately or alongside):
```text
# VID:PID|BUS_MODE|ID_PREFIX|DESCRIPTION
04f9:2201|ehci|brother_pte310bt|Brother PT-E310BT
```

### 4.2 User CLI (`/usr/local/bin/omarchy-win-usb`)
Interactive Bash TUI using `gum` (with standard shell `select`/prompt fallback):
- `omarchy-win-usb` (default interactive menu) / `list` / `add` / `remove` / `sync`
- **`add`:** Lists connected `lsusb` devices (filtering out Linux Foundation root hubs), prompts whether to enable **EHCI (USB 1.1/2.0 compatibility)** vs **xHCI (default USB 3.0)**, and applies changes via `/usr/local/libexec/omarchy-win-usb-apply` using a single `pkexec` prompt.
- **`list`:** Shows configured devices, live connection state (`lsusb`), active host kernel driver (`usblp`, etc.), and whether attached in the running QEMU monitor.
- **`remove`:** Removes a device from `/etc/omarchy/windows-usb.conf` and triggers `omarchy-win-usb-apply`.
- **`sync`:** Re-applies `/etc/omarchy/windows-usb.conf` after an `omarchy-windows-vm` reinstall/reset.

### 4.3 Hotplug Script Upgrade (`/usr/local/bin/omarchy-windows-usb-hotplug`)
Inspect the existing `/usr/local/bin/omarchy-windows-usb-hotplug` and `/etc/systemd/system/omarchy-windows-usb@.service` first, then extend `omarchy-windows-usb-hotplug` cleanly (keeping Garmin `091e` behavior 100% intact) so that:
- It looks up the triggered device's `VID:PID` in `/etc/omarchy/windows-usb.conf`.
- If `BUS_MODE=ehci`, it passes `bus=ehci.0` in the QEMU monitor `device_add usb-host,bus=ehci.0,hostdevice=/dev/bus/usb/BBB/DDD,id=<ID>` command.
- If `BUS_MODE=xhci`, it omits `bus=ehci.0` (attaching to default `qemu-xhci`).
- On `remove`, it sends `device_del <ID>` cleanly to `/run/shm/monitor.sock`.

### 4.4 Privileged Apply Helper (`/usr/local/libexec/omarchy-win-usb-apply`)
Invoked via `pkexec`:
1. Backs up `/var/lib/omarchy/windows/docker-compose.yml` to `/var/lib/omarchy/windows/backups/` (keeping the last 5 backups) and backs up `/usr/local/bin/omarchy-windows-usb-hotplug` before modifying it.
2. Updates `ARGUMENTS` in `/var/lib/omarchy/windows/docker-compose.yml`:
   - Preserves existing flags (`-rtc base=localtime,clock=host,driftfix=slew` and Garmin `091e`).
   - Ensures `-device usb-ehci,id=ehci` is present in `ARGUMENTS` whenever at least one device in `windows-usb.conf` uses `ehci` (and removes it if none remain).
   - Ensures boot-time `-device usb-host,...` flags match `windows-usb.conf` (with `bus=ehci.0` for `ehci` devices).
3. Updates `/etc/udev/rules.d/99-omarchy-windows-usb.rules` to keep the existing Garmin `091e` rule plus generated rules for every `VID:PID` in `windows-usb.conf` pointing to `omarchy-windows-usb@.service`.
4. Reloads udev (`udevadm control --reload-rules`) and triggers hotplug attach if the VM is currently running and the device is plugged in (notifying the user if a VM restart is required because `-device usb-ehci,id=ehci` was just added to QEMU boot arguments).

### 4.5 Update Survival Hook (`/etc/pacman.d/hooks/99-omarchy-windows-usb.hook`)
`PostTransaction` pacman hook on `omarchy*` packages that runs `/usr/local/libexec/omarchy-win-usb-apply --sync-only` so `omarchy-windows-vm` updates never wipe out your `ehci` controller or custom USB rules.

## 5. Repository & Installation Deliverables
Inside `/work/hotplugin` (for Forgejo repo `usbhotplugin`):
- **`README.md`:** Document architecture, usage (`omarchy-win-usb add/remove/list/sync`), EHCI vs xHCI notes, and installation.
- **`install.sh`:** Idempotent installer that deploys all scripts/hooks with proper ownership and permissions (`0755` for executables, `0644` for hooks/rules) via a single `pkexec` or `sudo` elevation.
- **`uninstall.sh`:** Cleanly removes installed binaries, udev custom entries, and pacman hook while preserving Garmin `091e` support and restoring the original compose backup.
- **`.gitignore`:** Ignore temporary/backup files if tested locally.
