# omarchy-win-usb

Pass selected USB devices into Omarchy's Windows VM (`dockurr/windows`) and keep that configuration across `omarchy-windows-vm` reinstalls.

Garmin Devices (`091e`) stay on the built-in hotplug rule. Other devices are listed in `/etc/omarchy/windows-usb.conf` and can attach on the default USB 3.0 controller (`xHCI`) or on an emulated USB 2.0 controller (`EHCI`).

## Why EHCI

The guest USB controller is `qemu-xhci`. USB 1.1 full-speed devices, including the Brother PT-E310BT (`04f9:2201`, 12 Mbps) and many printers, serial adapters, and audio interfaces, do not enumerate there. Those devices need an emulated USB 2.0 controller.

QEMU's standalone `usb-ehci` only has high-speed ports. Attaching the PT-E310BT there fails with `speed mismatch` and `failed to open host usb device`. EHCI mode therefore adds the ICH9 EHCI controller and its UHCI companions. The companions do not create a separate bus. Full-speed, low-speed, and high-speed devices all attach on `bus=ehci.0`, and QEMU hands the slower ones to UHCI.

```text
-device ich9-usb-ehci1,id=ehci,addr=1d.7
-device ich9-usb-uhci1,id=uhci1,masterbus=ehci.0,firstport=0,multifunction=on,addr=1d.0
-device ich9-usb-uhci2,id=uhci2,masterbus=ehci.0,firstport=2,addr=1d.1
-device ich9-usb-uhci3,id=uhci3,masterbus=ehci.0,firstport=4,addr=1d.2
-device usb-host,bus=ehci.0,vendorid=0xVVVV,productid=0xPPPP,id=name
```

That PCI controller cannot be hotplugged. The first time it replaces a running `usb-ehci`, Windows has to be restarted before a full-speed device can attach. The tool asks before it restarts. Choosing not to restart leaves the VM up.

`usblp` often owns a printer node (`/dev/usb/lp0`). Udev add, and a service that runs when the Windows container starts, unbind that interface before QEMU opens it. On add, an existing boot-time `id=` is removed with `device_del` and replaced with the live `/dev/bus/usb/BBB/DDD` node. If that attach fails, `usblp` is bound again.

## Layout

| File | Installed to |
| --- | --- |
| `bin/omarchy-win-usb` | `/usr/local/bin/omarchy-win-usb` |
| `bin/omarchy-windows-usb-hotplug` | `/usr/local/bin/omarchy-windows-usb-hotplug` |
| `libexec/omarchy-win-usb-apply` | `/usr/local/libexec/omarchy-win-usb-apply` |
| `libexec/omarchy-win-usb-compose.py` | `/usr/local/libexec/omarchy-win-usb-compose.py` |
| `hooks/99-omarchy-windows-usb.hook` | `/etc/pacman.d/hooks/99-omarchy-windows-usb.hook` |

Config lives in `/etc/omarchy/windows-usb.conf` (`root:root`, `0644`):

```text
# VID:PID|BUS_MODE|ID_PREFIX|DESCRIPTION
04f9:2201|ehci|brother_pte310bt|Brother PT-E310BT
```

The compose file stays `/var/lib/omarchy/windows/docker-compose.yml`. Each apply keeps a timestamped copy in `/var/lib/omarchy/windows/backups/` (five copies) and a one-time original used by uninstall. The RTC flags and the Garmin `091e` / `garmin_boot` device are preserved. After an Omarchy package update regenerates the compose file, the pacman hook runs `--sync-only` and puts the EHCI controller, configured devices, Garmin boot device, `/dev/bus/usb` mount, and USB cgroup rule back. It does not restart the VM.

Hotplug still uses the existing `omarchy-windows-usb@.service` and QEMU monitor at `/run/shm/monitor.sock` inside `omarchy-windows`. Garmin events stay `add-BBB-DDD`. Configured devices use `add-VVVV-PPPP-BBB-DDD` so removal still knows the QEMU id after sysfs is gone. EHCI devices are added with `bus=ehci.0`. xHCI devices omit the bus.

The `/dev/bus/usb` mount stays. QEMU's `hostdevice=` path and the Garmin rule both open `/dev/bus/usb/BBB/DDD` inside the container. Rules also create `/dev/omarchy-win-usb-VVVV-PPPP` symlinks on the host.

## Install

```bash
./install.sh
```

The script elevates once, with `sudo` when that works without a prompt, otherwise `pkexec`. It does not change the compose file. The first `add` or `sync` does.

## Use

```bash
omarchy-win-usb              # menu: Add, Remove, List, Re-sync, Quit
omarchy-win-usb list
omarchy-win-usb add
omarchy-win-usb remove
omarchy-win-usb sync
```

`add` hides Linux Foundation root hubs, recommends EHCI for printers, audio, serial, and other full-speed devices, and asks before restarting a running VM. Adding a VID:PID that is already configured replaces its mode, id, and label.

Non-interactive form:

```bash
omarchy-win-usb add --vid 04f9 --pid 2201 --mode ehci --id brother_pte310bt \
  --desc "Brother PT-E310BT" --restart no
```

`list` shows the saved devices, whether they are plugged in, the host driver (`usblp` and others), and whether that QEMU id is in the monitor's `info usb` output.

## Uninstall

```bash
./uninstall.sh
```

This removes the CLI, the apply helper, the pacman hook, and `windows-usb.conf`. It restores the previous hotplug script, the Garmin-only udev rule, and the compose backup taken before the first apply. A running VM is left running.
