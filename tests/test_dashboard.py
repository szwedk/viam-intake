"""Dashboard contract on ephemeral loopback, with a private fake home and no SSH."""
import base64
from contextlib import redirect_stdout
import hashlib
import http.client
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

import app
import card
import receive_g1
import release
import station

PIN = "ssh-ed25519 " + base64.b64encode(
    b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"x" * 32
).decode()
SECRET = "NeverShowSecret123"
SSID = "RoboStore-G1EDU-ABCDEF01"
FORM = dict(profile="unitree-dev", model="G1 EDU", serial="UNIT-01", host="pc2.example.invalid",
            key="receiving", user="technician", host_key=PIN, verified=True)
INFO = dict(hostname="ubuntu", arch="aarch64", cpu="ARM", board_model="NVIDIA Jetson Orin NX",
            nm_version="1.36.6", pc2_ethernet=True, has_viam=False, device_id="012345abcdef",
            wifi=[dict(interface="wlan0", state="connected", ap=True),
                  dict(interface="wlan1", state="disconnected", ap=True),
                  dict(interface="wlan2", state="unmanaged", ap=True)],
            extra=SECRET)


def fixture_bundle(path, offline):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("__main__.py", "raise SystemExit('fixture only')")
        z.writestr("receive_g1.py", (app.BASE / "receive_g1.py").read_bytes())
        z.writestr("release.py", "VERSION = '1.2.3'\n")
        if offline:
            for arch in ("aarch64", "x86_64"):
                z.writestr("viam-agent-v1.2.3-" + arch, b"fixture")
    path.with_suffix(".pyz.sha256").write_text(hashlib.sha256(path.read_bytes()).hexdigest()
                                              + "  " + path.name + "\n")


class DashboardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / "station"
        station.init(self.root)
        self.key = self.home / ".ssh" / FORM["key"]
        self.key.parent.mkdir(mode=0o700)
        station.publish(self.key, SECRET)
        self.enable(patch.object(Path, "home", return_value=self.home))
        self.remote = self.enable(patch.object(station, "run_remote", return_value=INFO))
        # Never run an actual SSH binary even if the HTTP implementation changes.
        self.enable(patch("station.subprocess.run", side_effect=AssertionError("Unexpected subprocess")))
        for name in ("ONLINE", "OFFLINE"):
            local = self.home / getattr(app, name).name
            fixture_bundle(local, name == "OFFLINE")
            self.enable(patch.object(app, name, local))
        self.console = app.Console(self.root)
        self.server = app.Server(("127.0.0.1", 0), app.Handler)
        self.server.console = self.console
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.host = f"127.0.0.1:{self.server.server_port}"
        self.session = self.console.token
        self.session = self.request("/api/register", dict(
            name="Test Operator", email="tech@example.invalid", station="Test station",
            password="Only a temporary fixture password."
        ))["token"]

    def enable(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def request(self, path, fields=None, *, headers=None, status=200, private_card=False):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=4)
        config = {"Host": self.host}
        body = None
        if fields is not None:
            config.update({"Origin": "http://" + self.host, "X-Intake-Session": self.session,
                           "Content-Type": "application/json"})
            body = fields if isinstance(fields, bytes) else json.dumps(fields).encode()
        config.update(headers or {})
        try:
            connection.request("GET" if body is None else "POST", path, body=body,
                               headers={key: value for key, value in config.items() if value is not None})
            reply = connection.getresponse()
            data = reply.read()
            self.assertEqual(reply.status, status, path)
            self.assertEqual(reply.getheader("Cache-Control"), "no-store")
            self.assertEqual(reply.getheader("X-Content-Type-Options"), "nosniff")
            self.assertEqual(reply.getheader("Cross-Origin-Resource-Policy"), "same-origin")
            self.assertIn("frame-ancestors 'none'", reply.getheader("Content-Security-Policy"))
            for forbidden in (self.console.token, PIN, str(self.key)):
                self.assertFalse(forbidden.encode() in data, "Unexpected station secret in response")
            if not private_card:
                for forbidden in (SECRET, SSID):
                    self.assertFalse(forbidden.encode() in data, "Unexpected private card data in response")
            if reply.getheader("Content-Type").startswith("application/json"):
                return json.loads(data)
            return data
        finally:
            connection.close()

    def probe(self):
        return self.request("/api/probe", FORM)["probe"]

    def approve(self, token, status=200, **changes):
        fields = dict(probe=token, serial=FORM["serial"], interface="wlan1", confirm="APPROVE")
        return self.request("/api/approve", {**fields, **changes}, status=status)

    def test_local_origin_session_and_body_limits(self):
        for invalid in ({"Origin": None}, {"Origin": "null"}, {"Origin": "https://example.invalid"},
                        {"Origin": "http://localhost:" + str(self.server.server_port)},
                        {"Host": "example.invalid", "Origin": "http://example.invalid"},
                        {"X-Intake-Session": None}, {"X-Intake-Session": "incorrect"},
                        {"Content-Type": "text/plain"}):
            with self.subTest(headers=invalid):
                self.request("/api/probe", FORM, headers=invalid, status=403)
        self.request("/api/probe", b"{}" + b" " * 16384, status=413)
        self.request("/api/probe", b"{", status=400)
        self.request("/api/probe", [], status=400)
        self.request("/health", headers={"Host": "example.invalid"}, status=403)
        self.remote.assert_not_called()
        self.assertFalse(self.console.pending)
        self.assertEqual(self.request("/api/queue", {})["jobs"], [])

    def test_public_routes_are_limited(self):
        health = self.request("/health")
        self.assertEqual(health["challenge"], hashlib.sha256(self.console.token.encode()).hexdigest())
        self.assertEqual(health["station"], "robostore-intake")
        self.assertEqual(self.request("/favicon.svg"), (app.WEB / "favicon.svg").read_bytes())
        home = app.WEB / "index.html"
        if not home.is_file():
            home = self.home / "index.html"
            home.write_text("<title>Intake fixture</title>")
        with patch.object(app, "WEB", home.parent):
            self.assertEqual(self.request("/"), home.read_bytes())
        for path in ("/app.py", "/web/favicon.svg", "/dashboard.json", "/api/queue",
                     "/cards/UNIT-01.html", "/dist/RoboStore-Viam.pyz", "/unlisted.unknown"):
            self.request(path, status=404)
        self.request("/api/unknown", {}, status=404)
        self.remote.assert_not_called()

    def test_invalid_operator_inputs_stop_before_ssh(self):
        (self.key.parent / "alias").symlink_to(self.key)
        for change in (dict(key="../outside"), dict(key=str(self.key)), dict(key="alias"),
                       dict(host="bad host"), dict(user="person@elsewhere"),
                       dict(host_key="unverified"), dict(verified=False), dict(verified=1),
                       dict(serial="bad serial"), dict(profile="platform"), dict(model="")):
            with self.subTest(change=change):
                self.request("/api/probe", {**FORM, **change}, status=409)
        self.key.chmod(0o644)
        self.request("/api/probe", FORM, status=409)
        self.key.unlink()
        self.request("/api/probe", FORM, status=400)
        self.remote.assert_not_called()
        self.assertFalse(self.console.pending)

    def test_g1_requires_fresh_authorized_edu_pc2(self):
        for change in (dict(pc2_ethernet=False), dict(board_model="Unknown"),
                       dict(has_viam=True), dict(hostname="unitree-g1-pc1"), dict(wifi=[])):
            self.remote.return_value = {**INFO, **change}
            self.request("/api/probe", FORM, status=409)
        self.remote.return_value = INFO
        self.request("/api/probe", {**FORM, "model": "G1"}, status=409)
        self.remote.side_effect = station.Offline
        self.request("/api/probe", FORM, status=409)
        self.assertFalse(self.console.pending)
        self.assertEqual(self.request("/api/queue", {})["jobs"], [])

    def test_approval_binds_serial_confirmation_and_checked_radio(self):
        for mismatch in (dict(serial="OTHER"), dict(confirm="YES"), dict(interface="wlan2")):
            self.approve(self.probe(), status=409, **mismatch)
        pending = self.probe()
        with patch.object(app.time, "monotonic", return_value=self.console.pending[pending][0] + 1):
            self.approve(pending, status=409)
        self.assertEqual(self.request("/api/queue", {})["jobs"], [])
        self.assertFalse(self.console.wake.is_set())

    def test_approved_job_stages_once_and_card_stays_private(self):
        address = {}
        def fake_probe(target, bundle, *, probe):
            address.update(target)
            return INFO
        self.remote.side_effect = fake_probe
        result = self.request("/api/probe", FORM)
        self.remote.assert_called_once()
        self.assertEqual(self.remote.call_args.args[1], self.console.online)
        self.assertEqual(self.remote.call_args.kwargs, {"probe": True})
        self.assertEqual(address, dict(host=FORM["host"], identity=str(self.key),
                                       host_key=PIN, user=FORM["user"]))
        self.assertEqual([x["interface"] for x in result["wifi"]], ["wlan0", "wlan1"])
        self.assertNotIn("extra", result["info"])
        self.assertEqual(self.request("/api/queue", {})["jobs"], [])
        proof = result["probe"]
        self.assertEqual(self.approve(proof), {"queued": "UNIT-01"})
        self.assertTrue(self.console.wake.is_set())
        self.approve(proof, status=409)
        self.approve(self.probe(), status=409)
        path = self.root / "inbox/UNIT-01.json"
        station.private(path)
        job = json.loads(path.read_bytes())
        self.assertEqual(job["interface"], "wlan1")
        self.assertEqual(job["device_id"], INFO["device_id"])
        self.assertEqual(job["identity"], str(self.key))
        self.assertEqual(self.request("/api/queue", {})["jobs"][0]["status"], "Pending")
        page = card.render(job["model"], job["serial"], SSID, SECRET)
        self.remote.reset_mock()
        self.remote.side_effect = None
        self.remote.return_value = dict(status="staged", ssid=SSID, card_html=page)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(station.sweep(self.root, self.console.offline), 0)
            self.assertEqual(station.sweep(self.root, self.console.offline), 0)
        self.remote.assert_called_once_with(job, self.console.offline)
        listing = self.request("/api/queue", {})["jobs"]
        self.assertEqual(len(listing), 1)
        self.assertEqual(set(listing[0]), {"serial", "received", "status", "card"})
        self.assertEqual((listing[0]["status"], listing[0]["card"]), ("Staged", True))
        fields = dict(serial=job["serial"])
        self.request("/api/card", fields, headers={"X-Intake-Session": None}, status=403)
        self.assertEqual(self.request("/api/card", fields, private_card=True), {"html": page})
        saved = self.root / "cards/UNIT-01.html"
        station.private(saved)
        saved.write_text(page + "<p>Changed</p>")
        self.request("/api/card", fields, status=409)
        saved.unlink()
        saved.symlink_to(self.key)
        self.request("/api/card", fields, status=409)

    def test_usb_archive_contains_only_verified_installer_and_guide(self):
        station.publish(self.root / "cards/UNIT-01.html", SECRET)
        data = self.request("/G1-Setup.zip")
        with zipfile.ZipFile(io.BytesIO(data)) as kit:
            self.assertIsNone(kit.testzip())
            self.assertEqual(set(kit.namelist()), {
                "G1-Setup/receive_g1.py", "G1-Setup/START-HERE.txt",
                "G1-Setup/dist/" + receive_g1.BUNDLE,
                "G1-Setup/dist/" + receive_g1.BUNDLE + ".sha256"})
            self.assertIn(b"sudo /usr/bin/python3 -I receive_g1.py", kit.read("G1-Setup/START-HERE.txt"))
            self.assertEqual(kit.read("G1-Setup/receive_g1.py"), (app.BASE / "receive_g1.py").read_bytes())
            kit.extractall(self.home)
        work = self.home / "verify"
        work.mkdir()
        self.assertEqual(receive_g1.verified_copy(self.home / "G1-Setup", work).read_bytes(),
                         self.console.offline)
        app.OFFLINE.with_suffix(".pyz.sha256").write_text("0" * 64 + "  " + receive_g1.BUNDLE)
        with self.assertRaises(station.Rejected):
            app.checked(app.OFFLINE)

    @unittest.skipUnless((app.BASE / "dist" / receive_g1.BUNDLE).is_file(), "No local offline build")
    def test_built_usb_kit_preserves_real_release_pins(self):
        bundle = app.checked(app.BASE / "dist" / receive_g1.BUNDLE)
        with zipfile.ZipFile(io.BytesIO(app.usb_kit(bundle))) as kit:
            archive = kit.read("G1-Setup/dist/" + receive_g1.BUNDLE)
            self.assertEqual(hashlib.sha256(archive).digest(), hashlib.sha256(bundle).digest())
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            for arch, digest in release.SHA.items():
                agent = z.read(f"viam-agent-v{release.VERSION}-{arch}")
                self.assertEqual(hashlib.sha256(agent).hexdigest(), digest)
