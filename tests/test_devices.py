"""Paired-device discovery fixtures. Only temporary records and simulated probes."""
import base64
import json
from pathlib import Path
import subprocess
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import devices
import station


ETH, RADIO = "02:00:00:00:00:01", "02:00:00:00:00:02"
WIRED, WIFI = "192.168.123.164", "10.11.12.13"
LOCAL = "fe80::1234%en7"
LINKS = {ETH: "ethernet", RADIO: "wifi"}
SEEN = {ETH: [WIRED], RADIO: [WIFI]}
DEVICE = "123456abcdef"
PIN = "ssh-ed25519 " + base64.b64encode(
    b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"x" * 32).decode()
INFO = dict(device_id=DEVICE, identity_source="jetson-serial", arch="aarch64",
            hostname="unitree-g1-d-pc2", board_model="NVIDIA Jetson Orin NX", pc2_ethernet=True,
            wifi=[dict(interface="wlan0", ap=True, state="connected")], nm_version="1.36.6",
            has_viam=False, configured=False, guarded=False, agent_state="inactive",
            links=[dict(mac=mac, kind=kind) for mac, kind in LINKS.items()], extra="private-fixture")
BUNDLE = b"probe fixture"


class DeviceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        self.enable(patch.object(Path, "home", return_value=home))
        self.root = home / "station"
        station.init(self.root)
        self.key = home / "fixture-key"
        station.publish(self.key, "fixture-key-contents")
        self.job = dict(host=WIRED, user="operator", identity=str(self.key), host_key=PIN,
                        model="G1-D", profile="unitree-dev", serial="DEMO-001",
                        device_id=DEVICE, interface="wlan0")
        self.record = self.root / "paired" / (DEVICE + ".json")
        self.remote = self.enable(patch.object(station, "run_remote", return_value=INFO))
        self.command = self.enable(patch.object(subprocess, "run", side_effect=AssertionError("No processes")))
        self.install = self.enable(patch.object(devices.catalog, "install", return_value="Tool transferred"))
        self.console = SimpleNamespace(root=self.root, online=BUNDLE, import_jobs=Mock(),
                                       accounts=SimpleNamespace(lock=threading.RLock(), authorize=Mock()))

    def enable(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def test_macos_neighbor_cache_normalizes_short_addresses_and_scopes_link_local(self):
        arp = ("? (192.168.123.164) at 2:0:0:0:0:1 on en7 ifscope [ethernet]\n"
               "? (10.11.12.13) at 2:0:0:0:0:2 on en0 ifscope [ethernet]\n"
               "? (10.0.0.1) at (incomplete) on en0\n? (8.8.8.8) at 2:0:0:0:0:1 on en0\n")
        ndp = (LOCAL + " 02:00:00:00:00:01 en7 12s S\n"
               "fe80::1%en0 02:00:00:00:00:02 en0 permanent R\n")
        self.command.side_effect = [subprocess.CompletedProcess([], 0, out) for out in (arp, ndp)]
        with patch.object(devices.sys, "platform", "darwin"):
            self.assertEqual(devices.neighbors(), {ETH: [WIRED, LOCAL], RADIO: [WIFI]})
        self.assertEqual([call.args[0] for call in self.command.call_args_list],
                         [("/usr/sbin/arp", "-an"), ("/usr/sbin/ndp", "-an")])
        self.remote.assert_not_called()

    def test_linux_neighbors_exclude_failed_public_and_invalid_hosts(self):
        rows = "\n".join(f"{address} dev eth0 lladdr {ETH} {state}" for address, state in (
            (WIRED, "REACHABLE"), ("fe80::1234", "STALE"), ("10.0.0.5", "FAILED"),
            ("127.0.0.1", "REACHABLE"), ("8.8.8.8", "STALE"), ("0.0.0.0", "STALE"),
            ("224.0.0.1", "DELAY"), ("999.1.2.3", "STALE"), ("2001:db8::1", "STALE")))
        self.command.side_effect = [subprocess.CompletedProcess([], 0, rows), FileNotFoundError(),
                                    subprocess.TimeoutExpired([], 3)]
        with patch.object(devices.sys, "platform", "linux"):
            self.assertEqual(devices.neighbors(), {ETH: [WIRED, "fe80::1234%eth0"]})
            self.assertEqual(self.command.call_args.args[0], ("ip", "neigh", "show"))
            self.assertEqual(devices.neighbors(), {})
            self.assertEqual(devices.neighbors(), {})
        self.remote.assert_not_called()

    def test_private_pairing_preserves_pins_and_rejects_existing_claims(self):
        for change in (dict(configured=True), dict(configured=None), dict(links=[]),
                       dict(links=[dict(kind="ethernet", mac="bad")])):
            with self.assertRaises(station.Rejected):
                devices.remember(self.root, self.job, {**INFO, **change})
        self.assertFalse(self.record.exists())
        devices.remember(self.root, self.job, INFO)
        station.private(self.record.parent, directory=True)
        station.private(self.record)
        original = self.record.read_bytes()
        self.assertEqual(json.loads(original), dict(job=self.job, links=LINKS))
        devices.remember(self.root, self.job, INFO)
        with self.assertRaises(station.Rejected):
            devices.remember(self.root, dict(self.job, user="another"), INFO)
        self.assertEqual(self.record.read_bytes(), original)
        self.record.chmod(0o644)
        with self.assertRaises(station.Rejected):
            list(devices.records(self.root))
        self.remote.assert_not_called()

    def test_paired_g1_d_verifies_both_transports_and_prefers_wired(self):
        devices.remember(self.root, self.job, INFO)
        seen = {ETH: [WIRED, LOCAL], RADIO: [WIFI], "02:00:00:00:00:03": ["10.1.2.3"]}
        with patch.object(devices, "neighbors", return_value=seen):
            self.assertEqual(devices.find(self.root, BUNDLE, selected="000000000000"), [])
            self.remote.assert_not_called()
            result = devices.dashboard(self.root, BUNDLE)
        self.assertEqual(len(result["devices"]), 1)
        row = result["devices"][0]
        self.assertEqual((row["label"], row["host"], row["transport"], row["verified"]),
                         ("G1-D · PC2", WIFI, "Ethernet + Wi-Fi", True))
        self.assertCountEqual([c.args[0]["host"] for c in self.remote.call_args_list], [WIRED, WIFI])
        for call in self.remote.call_args_list:
            self.assertEqual(call.args, (dict(self.job, host=call.args[0]["host"]), BUNDLE))
            self.assertEqual(call.kwargs, {"probe": True})
        for secret in (str(self.key), PIN, ETH, RADIO, INFO["extra"], self.job["user"]):
            self.assertNotIn(secret, json.dumps(result))
        self.remote.return_value = dict(INFO, nm_version="1.22.10", has_viam=True, guarded=True)
        with patch.object(devices, "neighbors", return_value=seen):
            match, = devices.find(self.root, BUNDLE, selected=DEVICE)
        self.assertEqual(match[0], self.job)
        self.assertEqual(match[2:], ("Ethernet + Wi-Fi", WIFI))
        scoped = devices.verified(self.job, LINKS, {ETH: [LOCAL]}, BUNDLE)
        self.assertEqual(scoped[0]["host"], LOCAL)

    def test_changed_claim_between_transports_cannot_offer_actions(self):
        self.remote.side_effect = [INFO, dict(INFO, configured=True)]
        self.assertIsNone(devices.verified(self.job, LINKS, SEEN, BUNDLE))

    def test_exposed_key_or_disconnected_pair_never_gets_probed(self):
        devices.remember(self.root, self.job, INFO)
        with patch.object(devices, "neighbors", return_value={}) as seen:
            self.assertEqual(devices.dashboard(self.root, BUNDLE)["devices"], [])
            self.key.chmod(0o644)
            seen.return_value = SEEN
            with self.assertRaises(station.Rejected):
                devices.find(self.root, BUNDLE)
        self.remote.assert_not_called()

    def test_missing_neighbors_and_changed_identity_never_authorize_a_match(self):
        def verify(seen):
            return devices.verified(self.job, LINKS, seen, BUNDLE)
        self.assertIsNone(verify({}))
        self.remote.assert_not_called()
        for change in (dict(device_id="000000000000"), dict(identity_source="machine-id"),
                       dict(hostname="unitree-g1-pc1"), dict(pc2_ethernet=False),
                       dict(links=[dict(mac=ETH, kind="wifi")])):
            self.remote.return_value = {**INFO, **change}
            self.assertIsNone(verify(SEEN))
        self.remote.side_effect = [station.Rejected("pin mismatch"), station.Offline()]
        self.assertIsNone(verify(SEEN))
        self.remote.side_effect = [station.Offline(), INFO]
        target, _, transport, display = verify(SEEN)
        self.assertEqual((target["host"], transport, display), (WIFI, "Wi-Fi", WIFI))

    def test_legacy_and_configured_devices_never_offer_viam_setup(self):
        def describe(**change):
            match = self.job, dict(INFO, **change), "Ethernet", WIRED
            row = devices.describe(self.root, match)
            return row["detail"], {item["id"] for item in row["actions"]}
        self.assertEqual(describe()[1], {"viam", "check"})
        for change in (dict(nm_version="1.22.10"), dict(wifi=[]), dict(has_viam=True),
                       dict(has_viam=None), dict(configured=True), dict(configured=None)):
            self.assertEqual(describe(**change)[1], {"check"})
        detail, actions = describe(nm_version="1.22.10", has_viam=True, guarded=True)
        self.assertIn("Waiting for customer credentials", detail)
        self.assertIn("hotspot unavailable", detail)
        self.assertEqual(actions, {"check"})
        with patch.object(devices.catalog, "available", return_value={"tool-demo": "Demo"}):
            self.assertEqual(describe(configured=True)[1], {"check"})
            self.assertEqual(describe()[1], {"check", "viam", "tool-demo"})

    def test_actions_reverify_authorize_and_queue_only_the_current_target(self):
        devices.remember(self.root, self.job, INFO)
        def act(action, **extra):
            return devices.act(self.console, dict(id=DEVICE, action=action, **extra), "session")
        with patch.object(devices, "neighbors", return_value={RADIO: [WIFI]}) as seen:
            self.assertIn("Wi-Fi", act("check")["message"])
            with self.assertRaises(station.Rejected):
                act("viam", host="other.invalid")
            self.remote.return_value = dict(INFO, configured=True)
            with self.assertRaises(station.Rejected):
                act("viam")
            self.remote.return_value = dict(INFO, device_id="000000000000")
            with self.assertRaises(station.Rejected):
                act("viam")
            self.remote.return_value = INFO
            self.console.accounts.authorize.side_effect = PermissionError
            with self.assertRaises(PermissionError):
                act("viam")
            self.console.accounts.authorize.side_effect = None
            self.console.import_jobs.assert_not_called()
            self.assertIn("Queued", act("viam")["message"])
            self.console.accounts.authorize.assert_called_with("session")
            self.console.import_jobs.assert_called_once_with({"jobs": [dict(self.job, host=WIFI)]}, "session")
            with self.assertRaises(station.Rejected):
                act("tool-unknown")
            self.install.assert_not_called()
            with patch.object(devices.catalog, "available", return_value={"tool-demo": "Demo"}):
                self.assertEqual(act("tool-demo"), {"message": "Tool transferred"})
                self.install.assert_called_once_with(self.root, dict(self.job, host=WIFI,
                                                    identity_source="jetson-serial"), "aarch64", "tool-demo")
            seen.return_value = {}
            with self.assertRaises(station.Rejected):
                act("check")


if __name__ == "__main__":
    unittest.main()
