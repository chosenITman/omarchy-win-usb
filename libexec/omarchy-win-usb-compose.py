#!/usr/bin/env python3
"""Update the Omarchy Windows compose file from windows-usb.conf.

Stdlib only. This edits the ARGUMENTS line, restores the USB bus mount the
QEMU hotplug path needs, and keeps the Garmin 091e boot device. Every other
line, including the password, is left as it was.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
from dataclasses import dataclass

CONF_HEADER = (
    "# VID:PID|BUS_MODE|ID_PREFIX|DESCRIPTION\n"
    "# Managed by omarchy-win-usb. Garmin 091e keeps its built-in rule.\n"
)
GARMIN_SPEC = "usb-host,vendorid=0x091e,id=garmin_boot"
# usb-ehci alone only exposes high-speed ports, so a full-speed printer such as
# the PT-E310BT fails with "speed mismatch". The ICH9 EHCI device plus its UHCI
# companions keeps the bus name ehci.0 and accepts that device there. The
# companions do not create a uhci1.0 bus.
EHCI_STACK = (
    "ich9-usb-ehci1,id=ehci,addr=1d.7",
    "ich9-usb-uhci1,id=uhci1,masterbus=ehci.0,firstport=0,multifunction=on,addr=1d.0",
    "ich9-usb-uhci2,id=uhci2,masterbus=ehci.0,firstport=2,addr=1d.1",
    "ich9-usb-uhci3,id=uhci3,masterbus=ehci.0,firstport=4,addr=1d.2",
)
USB_VOLUME = "- /dev/bus/usb:/dev/bus/usb"
UDEV_VOLUME = "- /run/udev:/run/udev:ro"
CGROUP_ITEM = '- "c 189:* rwm"'
RESERVED_IDS = {"ehci", "uhci1", "uhci2", "uhci3", "garmin_boot"}
IDENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,30}$")
VIDPID_RE = re.compile(r"^[0-9a-f]{4}$")
DESC_RE = re.compile(r"^[\x20-\x7e]{1,80}$")


@dataclass(frozen=True)
class Device:
    vid: str
    pid: str
    mode: str
    ident: str
    description: str

    @property
    def key(self) -> str:
        return f"{self.vid}:{self.pid}"


class ConfigError(ValueError):
    pass


def parse_vidpid(value: str) -> tuple[str, str]:
    text = value.strip().lower()
    if ":" not in text:
        raise ConfigError(f"expected VID:PID, got {value!r}")
    vid, pid = text.split(":", 1)
    if not VIDPID_RE.fullmatch(vid) or not VIDPID_RE.fullmatch(pid):
        raise ConfigError(f"VID and PID must be 4 hex digits, got {value!r}")
    return vid, pid


def validate_device(vid: str, pid: str, mode: str, ident: str, description: str) -> Device:
    vid = vid.strip().lower()
    pid = pid.strip().lower()
    mode = mode.strip().lower()
    ident = ident.strip()
    description = description.strip()
    if not VIDPID_RE.fullmatch(vid) or not VIDPID_RE.fullmatch(pid):
        raise ConfigError("VID and PID must be 4 hex digits")
    if mode not in {"ehci", "xhci"}:
        raise ConfigError("bus mode must be ehci or xhci")
    if not IDENT_RE.fullmatch(ident) or ident in RESERVED_IDS or ident.startswith("garmin_"):
        raise ConfigError(
            "id must start with a letter and contain only letters, digits, '_' and '-'"
        )
    if "|" in description or not DESC_RE.fullmatch(description):
        raise ConfigError("description must be 1-80 printable characters and contain no '|'")
    return Device(vid, pid, mode, ident, description)


def load_conf(text: str) -> list[Device]:
    devices: list[Device] = []
    seen: set[str] = set()
    ids: set[str] = set()
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.count("|") != 3:
            raise ConfigError(f"{lineno}: expected VID:PID|MODE|ID|DESCRIPTION")
        vidpid, mode, ident, description = line.split("|")
        try:
            vid, pid = parse_vidpid(vidpid)
            device = validate_device(vid, pid, mode, ident, description)
        except ConfigError as exc:
            raise ConfigError(f"{lineno}: {exc}") from exc
        if device.key in seen:
            raise ConfigError(f"{lineno}: duplicate {device.key}")
        if device.ident in ids:
            raise ConfigError(f"{lineno}: duplicate id {device.ident}")
        seen.add(device.key)
        ids.add(device.ident)
        devices.append(device)
    return devices


def render_conf(devices: list[Device]) -> str:
    lines = [CONF_HEADER.rstrip("\n")]
    for device in devices:
        lines.append(
            f"{device.vid}:{device.pid}|{device.mode}|{device.ident}|{device.description}"
        )
    return "\n".join(lines) + "\n"


def upsert(devices: list[Device], new: Device) -> list[Device]:
    kept = [device for device in devices if device.key != new.key and device.ident != new.ident]
    if any(device.ident == new.ident and device.key != new.key for device in devices):
        raise ConfigError(f"id {new.ident} is already used by another device")
    kept.append(new)
    return kept


def remove_device(devices: list[Device], vid: str, pid: str) -> list[Device]:
    key = f"{vid}:{pid}"
    kept = [device for device in devices if device.key != key]
    if len(kept) == len(devices):
        raise ConfigError(f"{key} is not configured")
    return kept


def _host_spec(device: Device) -> str:
    common = f"vendorid=0x{device.vid},productid=0x{device.pid},id={device.ident}"
    # Companions own the low- and full-speed ports, but the only attach bus is ehci.0.
    if device.mode == "ehci":
        return f"usb-host,bus=ehci.0,{common}"
    return f"usb-host,{common}"


def _is_ehci_controller(spec: str) -> bool:
    if spec == "usb-ehci,id=ehci" or spec.startswith("usb-ehci,id=ehci,"):
        return True
    if spec.startswith("ich9-usb-ehci1,id=ehci"):
        return True
    return spec.startswith("ich9-usb-uhci")


def _is_garmin_host(spec: str) -> bool:
    if not spec.startswith("usb-host,"):
        return False
    fields = spec.split(",")
    return "vendorid=0x091e" in fields


def rebuild_arguments(current: str, devices: list[Device]) -> str:
    tokens = current.split()
    kept: list[str] = []
    saw_garmin = False
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "-device" and index + 1 < len(tokens):
            spec = tokens[index + 1]
            index += 2
            if _is_ehci_controller(spec):
                continue
            if spec.startswith("usb-host,"):
                if _is_garmin_host(spec):
                    saw_garmin = True
                    kept.extend(["-device", spec])
                continue
            kept.extend(["-device", spec])
            continue
        kept.append(token)
        index += 1

    if not saw_garmin:
        kept.extend(["-device", GARMIN_SPEC])

    managed = [device for device in devices if device.vid != "091e"]
    if any(device.mode == "ehci" for device in managed):
        for spec in EHCI_STACK:
            kept.extend(["-device", spec])
    for device in managed:
        kept.extend(["-device", _host_spec(device)])
    return " ".join(kept)


def _split_lines(text: str) -> tuple[list[str], bool]:
    return text.splitlines(), text.endswith("\n")


def _join_lines(lines: list[str], newline_at_end: bool) -> str:
    text = "\n".join(lines)
    if newline_at_end or text:
        text += "\n"
    return text


def _key_index(lines: list[str], key: str) -> int | None:
    for index, line in enumerate(lines):
        if line.strip() == key:
            return index
    return None


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _block_end(lines: list[str], start: int) -> int:
    key_indent = _indent(lines[start])
    index = start + 1
    while index < len(lines):
        if lines[index].strip() == "":
            index += 1
            continue
        if _indent(lines[index]) <= key_indent:
            break
        index += 1
    return index


def _insert_at(lines: list[str], start: int, end: int) -> int:
    position = end
    while position > start + 1 and lines[position - 1].strip() == "":
        position -= 1
    return position


def _ensure_item(lines: list[str], key: str, item: str, needle: str) -> None:
    start = _key_index(lines, key)
    if start is None:
        raise ConfigError(f"compose file has no {key} entry")
    end = _block_end(lines, start)
    if any(needle in line for line in lines[start:end]):
        return
    item_indent = None
    for line in lines[start + 1 : end]:
        if line.strip().startswith("-"):
            item_indent = _indent(line)
            break
    if item_indent is None:
        item_indent = _indent(lines[start]) + 2
    lines.insert(_insert_at(lines, start, end), " " * item_indent + item)


def _ensure_cgroup(lines: list[str]) -> None:
    if any("189:*" in line for line in lines):
        return
    if _key_index(lines, "device_cgroup_rules:") is not None:
        _ensure_item(lines, "device_cgroup_rules:", CGROUP_ITEM, "189:*")
        return
    start = _key_index(lines, "devices:")
    if start is None:
        raise ConfigError("compose file has no devices: entry")
    end = _block_end(lines, start)
    key_indent = _indent(lines[start])
    block = [
        " " * key_indent + "device_cgroup_rules:",
        " " * (key_indent + 2) + CGROUP_ITEM,
    ]
    position = _insert_at(lines, start, end)
    for offset, line in enumerate(block):
        lines.insert(position + offset, line)


def update_compose(text: str, devices: list[Device]) -> str:
    lines, newline_at_end = _split_lines(text)
    found = False
    for index, line in enumerate(lines):
        match = re.fullmatch(r'(\s*ARGUMENTS:\s*)([\'"])(.*)\2(\s*)', line)
        if not match:
            continue
        if found:
            raise ConfigError("compose file has more than one ARGUMENTS line")
        rebuilt = rebuild_arguments(match.group(3), devices)
        lines[index] = f'{match.group(1)}"{rebuilt}"{match.group(4)}'
        found = True
    if not found:
        raise ConfigError("compose file has no ARGUMENTS line")
    _ensure_cgroup(lines)
    _ensure_item(lines, "volumes:", USB_VOLUME, "/dev/bus/usb:/dev/bus/usb")
    _ensure_item(lines, "volumes:", UDEV_VOLUME, "/run/udev:/run/udev:ro")
    return _join_lines(lines, newline_at_end)


def arguments_of(text: str) -> str:
    for line in text.splitlines():
        match = re.fullmatch(r'\s*ARGUMENTS:\s*([\'"])(.*)\1\s*', line)
        if match:
            return match.group(2)
    raise ConfigError("compose file has no ARGUMENTS line")


def ehci_enabled(text: str) -> bool:
    arguments = arguments_of(text)
    return "ich9-usb-ehci1,id=ehci" in arguments or "usb-ehci,id=ehci" in arguments


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def _atomic_write(path: str, text: str, mode: int, uid: int, gid: int) -> None:
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".omarchy-win-usb.", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        if os.geteuid() == 0:
            os.chown(tmp, uid, gid)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def write_conf(path: str, devices: list[Device]) -> None:
    parent = os.path.dirname(path)
    os.makedirs(parent, mode=0o755, exist_ok=True)
    if os.geteuid() == 0:
        mode, uid, gid = 0o644, 0, 0
    else:
        mode, uid, gid = 0o644, os.getuid(), os.getgid()
    _atomic_write(path, render_conf(devices), mode, uid, gid)


def write_compose(path: str, text: str) -> None:
    stat = os.stat(path)
    _atomic_write(path, text, stat.st_mode & 0o777, stat.st_uid, stat.st_gid)


def run(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Update the Windows VM compose USB devices")
    parser.add_argument("--compose", required=True)
    parser.add_argument("--conf", required=True)
    parser.add_argument("--dry-run", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add")
    add.add_argument("--vid", required=True)
    add.add_argument("--pid", required=True)
    add.add_argument("--mode", required=True)
    add.add_argument("--id", required=True)
    add.add_argument("--desc", required=True)

    remove = sub.add_parser("remove")
    remove.add_argument("--vid", required=True)
    remove.add_argument("--pid", required=True)

    sub.add_parser("sync")

    args = parser.parse_args(argv)
    try:
        current = load_conf(_read(args.conf)) if os.path.exists(args.conf) else []
        if args.command == "add":
            vid, pid = parse_vidpid(f"{args.vid}:{args.pid}")
            device = validate_device(vid, pid, args.mode, args.id, args.desc)
            updated = upsert(current, device)
        elif args.command == "remove":
            vid, pid = parse_vidpid(f"{args.vid}:{args.pid}")
            updated = remove_device(current, vid, pid)
        else:
            updated = current

        compose = _read(args.compose)
        before = ehci_enabled(compose)
        rewritten = update_compose(compose, updated)
        after = ehci_enabled(rewritten)
        changed = rewritten != compose or render_conf(updated) != (
            _read(args.conf) if os.path.exists(args.conf) else ""
        )
        if not args.dry_run:
            write_conf(args.conf, updated)
            write_compose(args.compose, rewritten)
    except (ConfigError, OSError) as exc:
        print(f"omarchy-win-usb-compose: {exc}", file=sys.stderr)
        return 1

    print(f"changed={int(changed)}")
    print(f"ehci_before={int(before)}")
    print(f"ehci_after={int(after)}")
    return 0


def main() -> None:
    sys.exit(run(sys.argv[1:]))


if __name__ == "__main__":
    main()
