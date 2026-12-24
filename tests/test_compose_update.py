#!/usr/bin/env python3
"""Behavior tests for the compose updater. No root and no Docker required."""

import importlib.util
import pathlib
import sys
import unittest

MODULE_PATH = pathlib.Path(__file__).resolve().parents[1] / "libexec" / "omarchy-win-usb-compose.py"
SPEC = importlib.util.spec_from_file_location("omarchy_win_usb_compose", MODULE_PATH)
assert SPEC and SPEC.loader
compose = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = compose
SPEC.loader.exec_module(compose)

LIVE = """\
services:
  windows:
    image: dockurr/windows
    container_name: omarchy-windows
    environment:
      VERSION: "11"
      RAM_SIZE: "8G"
      CPU_CORES: "2"
      DISK_SIZE: "64G"
      USERNAME: "user"
      PASSWORD: "not-the-real-secret"
      PROTECT: "Y"
      TZ: "America/Chicago"
      ARGUMENTS: "-rtc base=localtime,clock=host,driftfix=slew -device usb-host,vendorid=0x091e,id=garmin_boot"
    devices:
      - /dev/kvm
      - /dev/net/tun
    device_cgroup_rules:
      - "c 189:* rwm"
    cap_add:
      - NET_ADMIN
    ports:
      - 127.0.0.1:8006:8006
      - 127.0.0.1:3389:3389/tcp
      - 127.0.0.1:3389:3389/udp
    volumes:
      - /var/lib/omarchy/windows/mounts/users/1000/storage:/storage
      - /var/lib/omarchy/windows/mounts/users/1000/shared:/shared
      - /dev/bus/usb:/dev/bus/usb
      - /run/udev:/run/udev:ro
    restart: "no"
    stop_grace_period: 2m
"""

TEMPLATE = """\
services:
  windows:
    image: dockurr/windows
    container_name: omarchy-windows
    environment:
      VERSION: "11"
      RAM_SIZE: "8G"
      CPU_CORES: "2"
      DISK_SIZE: "64G"
      USERNAME: "user"
      PASSWORD: "not-the-real-secret"
      PROTECT: "Y"
      TZ: "America/Chicago"
      ARGUMENTS: "-rtc base=localtime,clock=host,driftfix=slew"
    devices:
      - /dev/kvm
      - /dev/net/tun
    cap_add:
      - NET_ADMIN
    ports:
      - 127.0.0.1:8006:8006
      - 127.0.0.1:3389:3389/tcp
      - 127.0.0.1:3389:3389/udp
    volumes:
      - /var/lib/omarchy/windows/mounts/users/1000/storage:/storage
      - /var/lib/omarchy/windows/mounts/users/1000/shared:/shared
    restart: "no"
    stop_grace_period: 2m
"""

BROTHER = compose.Device("04f9", "2201", "ehci", "brother_pte310bt", "Brother PT-E310BT")
SCANNER = compose.Device("04c5", "128d", "xhci", "fujitsu_scanner", "Fujitsu scanner")


def args_of(text: str) -> str:
    return compose.arguments_of(text)


class ComposeUpdateTest(unittest.TestCase):
    def test_add_ehci_preserves_rtc_garmin_and_secrets(self):
        updated = compose.update_compose(LIVE, [BROTHER])
        arguments = args_of(updated)
        self.assertIn("-rtc base=localtime,clock=host,driftfix=slew", arguments)
        self.assertIn("-device usb-host,vendorid=0x091e,id=garmin_boot", arguments)
        self.assertEqual(arguments.count("ich9-usb-ehci1,id=ehci"), 1)
        self.assertIn("ich9-usb-uhci1,id=uhci1", arguments)
        self.assertIn(
            "-device usb-host,bus=ehci.0,vendorid=0x04f9,productid=0x2201,id=brother_pte310bt",
            arguments,
        )
        self.assertNotIn("bus=uhci1.0", arguments)
        self.assertLess(arguments.find("ich9-usb-ehci1,id=ehci"), arguments.find("bus=ehci.0"))
        self.assertIn('PASSWORD: "not-the-real-secret"', updated)
        self.assertIn("/var/lib/omarchy/windows/mounts/users/1000/storage:/storage", updated)
        self.assertEqual(updated.count("/dev/bus/usb:/dev/bus/usb"), 1)
        self.assertEqual(updated.count("189:*"), 1)

    def test_second_apply_is_identical(self):
        once = compose.update_compose(LIVE, [BROTHER])
        twice = compose.update_compose(once, [BROTHER])
        self.assertEqual(once, twice)

    def test_mode_change_replaces_the_token(self):
        xhci = compose.Device("04f9", "2201", "xhci", "brother_pte310bt", "Brother PT-E310BT")
        updated = compose.update_compose(compose.update_compose(LIVE, [BROTHER]), [xhci])
        arguments = args_of(updated)
        self.assertNotIn("ich9-usb-ehci1", arguments)
        self.assertNotIn("bus=ehci.0", arguments)
        self.assertNotIn("bus=uhci1.0", arguments)
        self.assertNotIn("usb-ehci,id=ehci", arguments)
        self.assertEqual(arguments.count("vendorid=0x04f9"), 1)
        self.assertIn(
            "-device usb-host,vendorid=0x04f9,productid=0x2201,id=brother_pte310bt",
            arguments,
        )
        self.assertIn("vendorid=0x091e,id=garmin_boot", arguments)

    def test_removing_last_ehci_device_removes_the_controller(self):
        updated = compose.update_compose(compose.update_compose(LIVE, [BROTHER]), [])
        arguments = args_of(updated)
        self.assertNotIn("ich9-usb-ehci1", arguments)
        self.assertNotIn("usb-ehci", arguments)
        self.assertNotIn("0x04f9", arguments)
        self.assertIn("vendorid=0x091e,id=garmin_boot", arguments)
        self.assertIn("-rtc base=localtime,clock=host,driftfix=slew", arguments)

    def test_template_reset_restores_usb_infrastructure(self):
        updated = compose.update_compose(TEMPLATE, [BROTHER, SCANNER])
        arguments = args_of(updated)
        self.assertIn("vendorid=0x091e,id=garmin_boot", arguments)
        self.assertEqual(arguments.count("ich9-usb-ehci1,id=ehci"), 1)
        self.assertIn("bus=ehci.0,vendorid=0x04f9", arguments)
        self.assertIn("usb-host,vendorid=0x04c5,productid=0x128d,id=fujitsu_scanner", arguments)
        self.assertNotIn("bus=ehci.0,vendorid=0x04c5", arguments)
        self.assertNotIn("bus=uhci1.0", arguments)
        self.assertLess(arguments.find("ich9-usb-ehci1,id=ehci"), arguments.find("bus=ehci.0"))
        self.assertIn("device_cgroup_rules:", updated)
        self.assertIn('- "c 189:* rwm"', updated)
        self.assertIn("- /dev/bus/usb:/dev/bus/usb", updated)
        self.assertIn("- /run/udev:/run/udev:ro", updated)
        self.assertIn('PASSWORD: "not-the-real-secret"', updated)
        self.assertEqual(updated.count("189:*"), 1)
        self.assertEqual(updated.count("/dev/bus/usb:/dev/bus/usb"), 1)

    def test_garmin_in_the_conf_is_not_added_twice(self):
        garmin = compose.Device("091e", "4a1a", "ehci", "garmin_watch", "Garmin watch")
        updated = compose.update_compose(LIVE, [garmin, BROTHER])
        arguments = args_of(updated)
        self.assertEqual(arguments.count("vendorid=0x091e"), 1)
        self.assertIn("id=garmin_boot", arguments)
        self.assertIn("id=brother_pte310bt", arguments)

    def test_upsert_replaces_same_vid_pid(self):
        first = compose.upsert([], BROTHER)
        renamed = compose.Device("04f9", "2201", "xhci", "label_printer", "P-touch")
        updated = compose.upsert(first, renamed)
        self.assertEqual(len(updated), 1)
        self.assertEqual(updated[0].mode, "xhci")
        self.assertEqual(updated[0].ident, "label_printer")

    def test_rejects_bad_fields(self):
        with self.assertRaises(compose.ConfigError):
            compose.validate_device("04f9", "220", "ehci", "brother", "Brother")
        with self.assertRaises(compose.ConfigError):
            compose.validate_device("04f9", "2201", "ohci", "brother", "Brother")
        with self.assertRaises(compose.ConfigError):
            compose.validate_device("04f9", "2201", "ehci", "ehci", "Brother")
        with self.assertRaises(compose.ConfigError):
            compose.validate_device("04f9", "2201", "ehci", "uhci1", "Brother")
        with self.assertRaises(compose.ConfigError):
            compose.validate_device("04f9", "2201", "ehci", "brother", "has|pipe")

    def test_conf_round_trip(self):
        text = compose.render_conf([BROTHER, SCANNER])
        loaded = compose.load_conf(text)
        self.assertEqual(loaded, [BROTHER, SCANNER])


if __name__ == "__main__":
    unittest.main()
