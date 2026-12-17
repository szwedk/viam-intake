"""No network access. The receiver is exercised with a disposable local zipapp."""
import base64
import hashlib
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import station
import card
import segno

KEY = "ssh-ed25519 " + base64.b64encode(
    b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"k" * 32
).decode()
SECRET = "SampleNotReal12345"
SSID = "RoboStore-H2Plus-ABCDEF01"
PAGE = card.render("H2 Plus", "H2A123", SSID, SECRET)


class ToolReceiverTests(unittest.TestCase):
    def test_file_transfer_is_user_only_pinned_and_never_executes_or_replaces(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            hardware = home / "serial"
            hardware.write_bytes(b"fixture-12345\x00")
            device = hashlib.sha256(b"fixture-12345").hexdigest()[:12]
            code = (station.TOOL_RECEIVER.replace("/proc/device-tree/serial-number", str(hardware))
                    .replace("/etc/viam.json", str(home / "viam.json")))
            # Linux container tests may be running as uid 0. Exercise the dedicated non-root guard there.
            def send(body, target=device):
                digest = hashlib.sha256(body).hexdigest()
                return subprocess.run([sys.executable, "-I", "-c", code, "example", str(len(body)),
                                       digest, target, "jetson-serial"], env={"HOME": temp},
                                      input=body, cwd=temp, capture_output=True)
            body = b"#!/bin/sh\ntouch ran\n"
            dest = home / ".local/share/robostore-tools/example"
            self.assertNotEqual(send(body, "0"*12).returncode, 0)
            self.assertFalse(dest.exists())
            result = send(body)
            if os.geteuid() == 0:
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(dest.exists())
                return
            self.assertEqual(json.loads(result.stdout), {"status": "installed"})
            self.assertEqual(dest.read_bytes(), body)
            self.assertEqual(dest.stat().st_mode & 0o777, 0o700)
            self.assertFalse((home / "ran").exists())
            self.assertEqual(json.loads(send(body).stdout), {"status": "already-installed"})
            self.assertNotEqual(send(b"different").returncode, 0)
            self.assertEqual(dest.read_bytes(), body)
            (home / "viam.json").touch()
            self.assertNotEqual(send(body).returncode, 0)


class CableTests(unittest.TestCase):
    HOST = "192.168.123.164"

    @patch("station.sys.platform", "darwin")
    def test_customer_ethernet_requires_matching_scope_and_active_wired_route(self):
        for host, iface, kind, accept in (
                ("fe80::22%en12", "en12", "Ethernet", True),
                ("fe80::22%en7", "en12", "Ethernet", False),
                ("fe80::22%en12", "en12", "Wi-Fi", False),
                ("10.2.3.4", "en12", "Ethernet", True),
                ("10.2.3.4", "en12", "Wi-Fi", False)):
            with self.subTest(host=host, iface=iface, kind=kind):
                outputs = [f"interface: {iface}\nflags: <UP,HOST>\n",
                           f"Hardware Port: {kind}\nDevice: {iface}\n",
                           f"inet 10.2.3.5 netmask 0xffffff00\ninet6 fe80::33%{iface} prefixlen 64\nstatus: active"]
                with patch("station.subprocess.run", side_effect=[
                        subprocess.CompletedProcess([], 0, output) for output in outputs]):
                    if accept:
                        self.assertEqual(station.cable_interface(host), iface)
                    else:
                        with self.assertRaises(station.Rejected):
                            station.cable_interface(host)

    def test_customer_command_binds_cable_and_passes_sshd_peer_before_sudo(self):
        job = dict(profile="unitree-dev", model="G1 EDU", serial="DEMO-01", interface="wlan0",
                   host="10.1.2.3", host_key=KEY, identity="/fixture/key", user="operator",
                   device_id="012345abcdef")
        with patch("station.cable_interface", return_value="en12") as interface, patch(
                "station.subprocess.run", return_value=subprocess.CompletedProcess([], 0, b"{}")) as run:
            station.run_remote(job, b"offline", customer=True)
            interface.assert_called_once_with(job["host"])
            args = run.call_args.args[0]
            self.assertIn("BindInterface=en12", args)
            self.assertIn("StrictHostKeyChecking=yes", args)
            self.assertGreaterEqual(run.call_args.kwargs["timeout"], 240)
            self.assertEqual(run.call_args.kwargs["input"], b"offline")
            command = shlex.split(args[-1])
            self.assertEqual(command[:3], ["/usr/bin/sudo", "-n", "--"])
            self.assertEqual(command[command.index("customer")+1:], [
                "--profile", "unitree-dev", "--model", "G1 EDU", "--serial", "DEMO-01",
                "--interface", "wlan0", "--device-id", "012345abcdef",
                "--export-card", "--ethernet-peer=${SSH_CONNECTION%% *}"])
            interface.side_effect = station.Rejected("cable removed")
            with self.assertRaises(station.Rejected):
                station.run_remote(job, b"offline", customer=True)
            self.assertEqual(run.call_count, 1)

    @patch("station.sys.platform", "darwin")
    def test_direct_route_is_wired_and_on_subnet(self):
        route = "interface: en12\nflags: <UP,HOST>\n"
        ports = "Hardware Port: USB 10/100/1000 LAN\nDevice: en12\n"
        state = "inet 192.168.123.99 netmask 0xffffff00\nstatus: active"
        for parts in ((route, ports, state), (route + "GATEWAY", ports, state),
                      (route, ports.replace("LAN", "Wi-Fi"), state),
                      (route, ports, state.replace("123", "1")), (route, ports, "status: inactive")):
            with patch("station.subprocess.run", side_effect=[
                    subprocess.CompletedProcess([], 0, output) for output in parts]):
                if parts == (route, ports, state):
                    self.assertEqual(station.cable_interface(self.HOST), "en12")
                else:
                    with self.assertRaises(station.Rejected):
                        station.cable_interface(self.HOST)

    @patch("station.sys.platform", "linux")
    def test_linux_rejects_routed_targets(self):
        route = dict(dev="eth0", prefsrc="192.168.123.99")
        with patch("station.subprocess.run", side_effect=[
                subprocess.CompletedProcess([], 0, json.dumps([record])) for record in
                (route, dict(route, gateway="192.168.123.1"), dict(route, dev="wlan0"))]):
            self.assertEqual(station.cable_interface(self.HOST), "eth0")
            for _ in range(2):
                with self.assertRaises(station.Rejected):
                    station.cable_interface(self.HOST)

    def test_lookup_requires_one_specific_trusted_key(self):
        good = self.HOST + " " + KEY
        for case in (good, "", "* " + KEY, "@revoked " + good, good + "\n@revoked " + good):
            with patch("station.subprocess.run", return_value=subprocess.CompletedProcess([], 0, case)):
                if case == good:
                    self.assertEqual(station.trusted_cable_key(self.HOST), KEY)
                else:
                    with self.assertRaises(station.Rejected):
                        station.trusted_cable_key(self.HOST)

    def test_cable_batch_selects_only_a_preverified_key(self):
        def fixture_key(octet):
            wire = base64.b64decode(KEY.split()[1])[:-32] + octet * 32
            return "ssh-ed25519 " + base64.b64encode(wire).decode()

        host = "192.168.123.164"
        entry = lambda key: host + " " + key + "\n"
        first, second = entry(KEY), entry(fixture_key(b"b"))
        known = subprocess.CompletedProcess([], 0, first + second)
        for reply in (second, first + second, "", entry(fixture_key(b"z")), second.replace(host, "other")):
            with patch("station.cable_interface", return_value="en7") as wired, patch(
                    "station.subprocess.run", side_effect=[known, subprocess.CompletedProcess([], 0, reply)]) as run:
                if reply == second:
                    self.assertEqual(station.trusted_cable_key(host), fixture_key(b"b"))
                else:
                    with self.assertRaises(station.Rejected):
                        station.trusted_cable_key(host)
                wired.assert_called_once_with(host)
                self.assertEqual(run.call_args.args[0][-1], host)
        with patch("station.cable_interface", side_effect=station.Rejected("No cable")), patch(
                "station.subprocess.run", return_value=known) as run:
            with self.assertRaises(station.Rejected):
                station.trusted_cable_key(host)
            self.assertEqual(run.call_count, 1)


class StationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "queue"
        station.init(self.root)
        identity = Path(tmp.name) / "id with spaces"
        identity.touch(mode=0o600)
        self.key = identity.with_name("public-key")
        self.key.write_text(KEY + " robot\n")
        self.job = dict(host="robot.invalid", user="tech", identity=str(identity), host_key=KEY,
                        serial="H2A123", interface="wlan0", model="H2 Plus",
                        profile="h2-plus-pc2", device_id="123456abcdef")
        self.inbox = self.root / "inbox/H2A123.json"
        self.card = self.root / "cards/H2A123.html"
        self.app = self.root / "fake.pyz"
        with zipfile.ZipFile(self.app, "w") as z:
            z.writestr("__main__.py", "import json,sys; print(json.dumps(sys.argv))")
        self.data = station.load_bundle(self.app)
        self.logs = StringIO()
        redirect = redirect_stdout(self.logs)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)
        self.real_run = subprocess.run
        fake = patch("station.subprocess.run")
        self.ssh = fake.start()
        self.addCleanup(fake.stop)
        self.ssh.return_value = self.result()

    def result(self, rc=0, err=SECRET, status="staged", ssid=SSID, body=PAGE):
        return subprocess.CompletedProcess([], rc, json.dumps(dict(
            status=status, ssid=ssid, card_html=body)).encode(), err.encode())

    def queue(self, **fields):
        station.publish(self.inbox, json.dumps({**self.job, **fields}))

    def cli(self, mode):
        args = [mode, "--root", str(self.root)]
        for name in station.TARGET + (() if mode == "probe" else station.INSTALL):
            args.extend(["--" + name.replace("_", "-"),
                         str(self.key) if name == "host_key" else self.job[name]])
        if mode == "probe":
            args += ["--bundle", str(self.app)]
        return station.main(args)

    def test_pin_command_and_private_card(self):
        def fake(command, **kwargs):
            self.assertEqual(kwargs["input"], self.data)
            self.assertEqual((Path(kwargs["cwd"]) / "known_hosts").read_text(),
                             "intake-target " + KEY + "\n")
            for flag in ("BatchMode=yes", "StrictHostKeyChecking=yes", "HostKeyAlias=intake-target",
                         "GlobalKnownHostsFile=/dev/null", "UserKnownHostsFile=known_hosts",
                         "IdentitiesOnly=yes", "PasswordAuthentication=no", "ForwardAgent=no"):
                self.assertIn(flag, command)
            tokens = shlex.split(command[-1])
            self.assertEqual(tokens[:6], ["/usr/bin/sudo", "-n", "--", "/usr/bin/python3", "-I", "-c"])
            self.assertIn("H2 Plus", tokens)
            self.assertEqual(tokens[-1], "--export-card")
            return self.result()

        self.ssh.side_effect = fake
        self.assertEqual(self.cli("approve"), 0)
        self.assertEqual(self.inbox.stat().st_mode & 0o777, 0o600)
        self.assertEqual(station.sweep(self.root, self.data), 0)
        self.assertEqual(self.card.read_text(), PAGE)
        self.assertEqual(self.card.stat().st_mode & 0o777, 0o600)
        self.assertTrue((self.root / "done" / self.inbox.name).exists())
        self.assertFalse(self.inbox.exists())
        self.assertEqual(station.sweep(self.root, self.data), 0)
        self.queue()
        self.assertEqual(station.sweep(self.root, self.data), 1)
        self.ssh.assert_called_once()
        self.assertNotIn(SECRET, self.logs.getvalue())

    def test_retry_only_offline(self):
        self.queue()
        self.ssh.side_effect = [self.result(255, "ssh: connect to host robot.invalid port 22: Connection refused"),
                                self.result(status="already-staged")]
        self.assertEqual(station.sweep(self.root, self.data), 2)
        self.assertTrue(self.inbox.exists())
        self.assertEqual(station.sweep(self.root, self.data), 0)
        self.assertEqual(self.card.read_text(), PAGE)
        self.assertNotIn(SECRET, self.logs.getvalue())

    def test_untrusted_card_never_reaches_disk(self):
        for result in (
            self.result(body=PAGE + "<script>bad()</script>"),
            self.result(body=PAGE.replace("<svg ", "<svg hidden ")),
            self.result(body=PAGE.replace(SECRET, "DifferentValue1234")),
            self.result(body=PAGE.replace("H2A123", "H2A999")),
            self.result(body=PAGE.replace("H2 Plus", "Other Model")),
            self.result(ssid="RoboStore-H2Plus-11111111"),
            self.result(body=PAGE[:500]),
            self.result(body="x" * 131073),
            self.result(body=card.render("H2 Plus", "H2A123", "RoboStore-G1-11111111", SECRET),
                        ssid="RoboStore-G1-11111111"),
        ):
            self.queue()
            self.ssh.return_value = result
            self.assertEqual(station.sweep(self.root, self.data), 1)
            self.assertFalse(self.card.exists())
            self.assertFalse((self.root / "done" / self.inbox.name).exists())
        for path in (self.root / "held").iterdir():
            self.assertNotIn(SECRET, path.read_text())
        self.assertNotIn(SECRET, self.logs.getvalue())
        self.assertNotIn(SSID, self.logs.getvalue())

    def test_local_validation_and_frozen_import(self):
        for job in ({**self.job, "serial": "OTHER"}, {**self.job, "model": "G1 EDU"}):
            with self.assertRaises(station.Rejected):
                station.validated_card(job, PAGE)
        station._card_renderer.cache_clear()
        self.addCleanup(station._card_renderer.cache_clear)
        with patch.object(sys, "frozen", True, create=True), patch.object(
                station, "load_bundle", side_effect=AssertionError("frozen app must use embedded code")):
            self.assertEqual(station.validated_card(self.job, PAGE), PAGE)

    def test_unverified_selected_bundle_never_supplies_local_code(self):
        archive = self.root / "untrusted.pyz"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("__main__.py", "pass")
            z.writestr("card.py", "raise AssertionError('unverified local import')")
        self.queue()
        self.assertEqual(station.sweep(self.root, station.load_bundle(archive)), 0)
        self.assertEqual(self.card.read_text(), PAGE)

    def test_isolated_watcher_and_portable_kit_use_only_verified_sibling(self):
        # Replicate the login agent's file layout. No user site, working-directory
        # module, checkout, network access or installed QR dependency is available.
        app = self.root.parent / "portable kit"
        archive = app / "dist" / "RoboStore-Viam.pyz"
        archive.parent.mkdir(parents=True)
        (app / "station.py").write_bytes(Path(station.__file__).read_bytes())
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("__main__.py", "raise AssertionError('do not run the archive')")
            z.write(card.__file__, "card.py")
            for source in Path(segno.__file__).parent.glob("*.py"):
                z.write(source, "segno/" + source.name)
        sidecar = archive.with_suffix(".pyz.sha256")
        sidecar.write_text(hashlib.sha256(archive.read_bytes()).hexdigest() + "  " + archive.name + "\n")
        (self.root / "card.py").write_text("raise AssertionError('unexpected queue import')")
        with zipfile.ZipFile(self.app, "a") as z:
            z.writestr("card.py", "raise AssertionError('do not import the selected --bundle')")
        script = """
import sys, json, runpy
from pathlib import Path
ns = runpy.run_path(sys.argv[1])
def fake_remote(job, bundle):
    if sys.argv[4] == 'tampered':
        raise AssertionError('local renderer must be checked before SSH')
    return json.load(sys.stdin)
ns['take_job'].__globals__['run_remote'] = fake_remote
sys.exit(ns['main'](['once', '--root', sys.argv[2], '--bundle', sys.argv[3]]))
"""
        for flags, mode in ((["-I", "-S"], "isolated"), (["-E", "-S"], "portable"),
                            (["-I", "-S"], "tampered")):
            with self.subTest(mode=mode):
                if mode == "tampered":
                    sidecar.write_text("0" * 64 + "  " + archive.name + "\n")
                self.queue()
                result = self.real_run(
                    [sys.executable, *flags, "-B", "-c", script, str(app / "station.py"),
                     str(self.root), str(self.app), mode],
                    cwd=self.root, input=self.result().stdout, capture_output=True, timeout=15,
                )
                self.assertNotIn(SECRET.encode(), result.stdout + result.stderr)
                self.assertEqual(result.stderr, b"")
                if mode == "tampered":
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(b"checksum mismatch", result.stdout)
                    self.assertFalse(self.card.exists())
                    self.assertTrue((self.root / "held" / self.inbox.name).exists())
                else:
                    self.assertEqual(result.returncode, 0)
                    self.assertEqual(self.card.read_text(), PAGE)
                    self.card.unlink()
                    (self.root / "done" / self.inbox.name).unlink()

    def test_failures_held_without_remote_output(self):
        for result in (self.result(255, "Host key verification failed. " + SECRET),
                       self.result(1), self.result(status="claimed"),
                       subprocess.CompletedProcess([], 0, b"bad json", SECRET.encode())):
            self.queue()
            self.ssh.return_value = result
            self.assertEqual(station.sweep(self.root, self.data), 1)
            self.assertFalse(self.inbox.exists())
            self.assertFalse(self.card.exists())
        for path in (self.root / "held").iterdir():
            self.assertNotIn(SECRET, path.read_text())
        self.assertNotIn(SECRET, self.logs.getvalue())

    def test_reject_before_connection(self):
        for bad in ({"host": "-oProxyCommand=anything"}, {"model": "$(touch /tmp/untrusted)"},
                    {"device_id": "bad"}, {"serial": "../other"}, {"serial": "MISMATCH"},
                    {"host_key": KEY + "\n" + KEY}, {"host_key": "ssh-ed25519 AAAA"},
                    {"profile": "PC1"}, {"extra": "unexpected"}, {"user": "user@other"}):
            self.queue(**bad)
            self.assertEqual(station.sweep(self.root, self.data), 1)
        self.queue()
        self.inbox.chmod(0o644)
        self.assertEqual(station.sweep(self.root, self.data), 1)
        self.inbox.symlink_to(self.key)
        self.assertEqual(station.sweep(self.root, self.data), 1)
        self.assertTrue(self.key.exists())
        self.ssh.assert_not_called()

    def test_probe_is_unprivileged_and_limits_output(self):
        self.ssh.return_value = subprocess.CompletedProcess([], 0, json.dumps(
            {"device_id": self.job["device_id"], "extra": SECRET}).encode(), SECRET.encode())
        self.assertEqual(self.cli("probe"), 0)
        command = shlex.split(self.ssh.call_args.args[0][-1])
        self.assertEqual(command[0], "/usr/bin/python3")
        self.assertEqual(command[-1], "probe")
        self.assertNotIn(SECRET, self.logs.getvalue())
        self.assertIn(self.job["device_id"], self.logs.getvalue())

    def test_real_receiver_in_private_temp_checks_digest_and_cleans_up(self):
        self.queue(user="root")
        self.assertEqual(station.sweep(self.root, self.data), 0)
        command = shlex.split(self.ssh.call_args.args[0][-1])
        self.assertEqual(command[0], "/usr/bin/python3")
        command[0] = sys.executable
        result = self.real_run(command, input=self.data, capture_output=True, check=True)
        path, *args = json.loads(result.stdout)
        self.assertFalse(Path(path).parent.exists())
        self.assertEqual(args[0], "install")
        self.assertEqual(args[-1], "--export-card")
        self.assertEqual(args[args.index("--model") + 1], "H2 Plus")
        result = self.real_run(command, input=self.data[:-1] + b"x", capture_output=True)
        self.assertEqual(result.returncode, 65)


if __name__ == "__main__":
    unittest.main()
